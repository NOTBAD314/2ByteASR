"""The short form of the edit history: exact, self-sufficient in every file, and gradual for old projects."""
import copy
import json
import marshal
import os
import pickle
import random

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from tests.test_everyday_edits_stay_fast_20261223 import opened
from tests.test_managed_recognition_project_20261207 import recognised
from twobyteasr.projects import compact_history, edit_journal, history_compaction
from twobyteasr.projects.compact_history import Library, PackedStep, is_packed, pack, unpack
from twobyteasr.projects.edit_journal import KEY, JournalRecords, JsonDelta, plain_graph, saved_graph
from twobyteasr.projects.studio_project import (load_project, project_content_fingerprint, save_autosave_revision,
                                                save_project, save_project_revision)
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.timeline.studio_clip_edit import clip_edit_command


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def exact(left, right):
    """The same to the last byte, whatever order a node names its fields in."""
    in_order = lambda rows: [(key, sorted(node.items())) if isinstance(node, dict) else (key, node) for key, node in rows]
    if isinstance(left, list) and left and isinstance(left[0], tuple):
        left, right = in_order(left), in_order(right)
    return marshal.dumps(left, 2) == marshal.dumps(right, 2)


def moved_captions(count, by, start=0, seed=1):
    """What a ripple writes: each caption's times and all its words, one record per number."""
    rng, records = random.Random(seed), []
    for number in range(count):
        base = start + number * 1000
        path = ['studio_state', 'caption_timeline', 'instances', f'字幕-{number}']
        records.append([[*path, 'start_ms'], [base], [base + by]])
        for word in range(4):
            at = base + word * 200 + rng.randrange(20)
            records.append([[*path, 'words', word, 'start'], [at], [at + by]])
        records.append([['cues', number, 'start_ms'], [base], [base + by]])
    return records


ODD = [
    [['cues', 3, 'text'], ['第一行\n第二行 "引號" \\'], ['\ud83d 殘缺的代理對']],
    [['studio_state', 'x'], [], [None]],
    [['studio_state', 'y'], [1.0], [1]],
    [['studio_state', 'z'], [True], [False]],
    [['video_tracks', 0, 'clips', 2, 'timeline_in_ms'], [5], [9.5]],
    [['cues', 0, 'start_ms'], [10], [-90]],
    [['cues'], [dict(id='a', start_ms=5, end_ms=9, text='x')], [], 7],
    [['cues'], [dict(id='a', start_ms=5, end_ms=9), dict(id='b', start_ms=True)], [dict(id='c'), 4], 0],
    [['edit_sequence', 'segments'], [dict(timeline_in_ms=n, timeline_out_ms=n+5, start_ms=None) for n in range(4)],
     [dict(timeline_in_ms=n, start_ms=n-3) for n in range(3)], 2],
    [['speaker_fields'], [], [], 'speaker_fields_v1'],
    [['a', 1, 2], [{'9': 1, 'b': [1, 2.5, None, {'c': '∅'}]}], [float('inf')]],
]


def test_every_kind_of_record_comes_back_exactly():
    for seed in range(20):
        rng = random.Random(seed)
        records = moved_captions(40, rng.choice((-700, 1, 12345)), seed=seed)
        for row in ODD:
            records.insert(rng.randrange(len(records)), copy.deepcopy(row))
        step = pack(records)
        assert exact(unpack(step), records) and step.count == len(step.records())
        assert exact(step.preview(5), records[:5])
        assert exact(unpack(pickle.loads(pickle.dumps(step))), records)
    assert pack([[['x'], [{1: 2}], []]]) is None                  # JSON would turn the key into text
    assert pack([('x', [1], [2])]) is None or exact(unpack(pack([('x', [1], [2])])), [('x', [1], [2])])


def test_later_steps_point_at_the_shapes_of_earlier_ones():
    library, steps = Library(), []
    for number in range(12):
        step = pack(moved_captions(300, -700, start=60_000 - 700 * number), library)
        library.add(step.own)
        steps.append(step)
    assert steps[0].own is not None and all(step.own is None for step in steps[1:])
    assert all(step.size * 50 < len(marshal.dumps(step.records(), 2)) for step in steps[1:])


def graph_of(records):
    nodes, parent = {}, 'root'
    for number, step in enumerate(records):
        nodes[f'{99 - number:02d}'] = dict(parent=parent, time=f'2026-12-23T00:00:{number:02d}', label='波纹删除',
                                           delta=JournalRecords.of(step), star=False)
        parent = f'{99 - number:02d}'
    return dict(head=parent, nodes=nodes)


def steps_of(count=6, captions=80):
    return [moved_captions(captions, -700, start=60_000 - 700 * number) for number in range(count)]


def test_the_saved_form_reads_back_and_an_earlier_view_is_complete_by_itself():
    records = steps_of()
    graph = graph_of(records)
    saved = json.loads(json.dumps(saved_graph(graph)))
    assert all(is_packed(node['delta']) for node in saved['nodes'].values())
    again = edit_journal.readable(saved)
    assert exact([node['delta'] for node in plain_graph(again)['nodes'].values()], records)
    # The step that brought the shapes is not in this view of the history (undone and set aside).
    later = dict(again, nodes={key: node for key, node in again['nodes'].items() if key != '99'})
    alone = edit_journal.readable(json.loads(json.dumps(saved_graph(later))))
    assert exact([node['delta'] for node in plain_graph(alone)['nodes'].values()], records[1:])


def test_a_step_whose_shapes_are_lost_stays_as_saved_and_the_rest_opens():
    saved = json.loads(json.dumps(saved_graph(graph_of(steps_of()))))
    lost = copy.deepcopy(saved)
    lost['nodes']['99']['delta'] = []
    read = edit_journal.readable(lost)
    assert read['nodes']['98']['delta'] == saved['nodes']['98']['delta']
    assert json.loads(json.dumps(saved_graph(read)))['nodes'] == lost['nodes']


@pytest.fixture
def path(tmp_path):
    project = recognised(11)
    for cue, later in zip(project.cues, project.cues[1:]):
        # Captions that overlap are settled again on every open: a separate, known matter.
        cue.end_ms = min(cue.end_ms, later.start_ms - 40)
    return save_project(project, tmp_path/'p.2byteproj')


class Page(QWidget):
    def __init__(self, project):
        super().__init__()
        self.project = project


def edited(path, count=5):
    """Ripples in a real project, through the real history."""
    project, owner = opened(path)
    page = Page(project)
    stack = history.HistoryStack(page)
    for number in range(count):
        track = project.video_tracks[0]
        clip = track.clips[-1]
        stack.push(clip_edit_command(project, track.id, 'ripple_start', clip_id=clip.id,
                                     time_ms=clip.timeline_in_ms + 700 + number))
    return project, owner, stack, page


def steps(graph):
    return sorted(plain_graph(graph)['nodes'].items())


def times(project):
    return [(cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in sorted(project.cues, key=lambda c: c.id)]


def revision_of(project):
    store = StudioRevisionStore(project, revision=1)
    owner = vars(project)['_formal_owner']
    if owner.snapshot is None:
        owner.publish(store.persistence)
    return owner.pin(project)


def test_a_project_saved_with_short_steps_opens_and_walks_back(path, tmp_path):
    project, owner, stack, _page = edited(path)
    assert not owner.legacy
    records = {key: list(node['delta']) for key, node in project.studio_state[KEY]['nodes'].items()}
    out = save_project(project, tmp_path/'again.2byteproj')
    raw = json.loads(out.read_text(encoding='utf-8'))['studio_state'][KEY]['nodes']
    assert sum(is_packed(node['delta']) for node in raw.values()) >= 5
    reopened, _owner = opened(out)
    found = plain_graph(reopened.studio_state[KEY])['nodes']
    assert exact(records, {key: found[key]['delta'] for key in records})
    walker = history.HistoryStack(page := Page(reopened))
    assert walker.checkout(history.ROOT) and page
    assert times(reopened) == times(load_project(path))
    walker.undo()
    assert times(reopened) == times(project)


def test_a_project_with_short_steps_can_be_bound_without_the_deferred_index(path, tmp_path, monkeypatch):
    from twobyteasr.projects import recognition_evidence_store
    from twobyteasr.projects.save_ownership import bind_studio_reader
    monkeypatch.setattr(recognition_evidence_store, 'MIN_BYTES', 64)     # evidence in its own file, as on real films
    project, _owner, _stack, _page = edited(path)
    saved = save_project(project, tmp_path / 'short.2byteproj')
    assert b'@packed' in saved.read_bytes()
    again = load_project(saved, defer_caption_index=False)
    bind_studio_reader(again)
    assert vars(again)['_formal_owner'].studio_bound and len(again.cues) == len(project.cues)


def test_an_older_file_with_full_steps_opens_and_becomes_small_when_saved(path, tmp_path):
    project, _owner, _stack, _page = edited(path)
    data = project.to_dict()
    data['studio_state'][KEY] = plain_graph(project.studio_state[KEY])
    old = tmp_path/'old.2byteproj'
    old.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    opened_old = load_project(old)
    graph = opened_old.studio_state[KEY]
    assert exact(steps(graph), steps(data['studio_state'][KEY]))
    out = save_project(opened_old, tmp_path/'new.2byteproj')
    history_of = lambda file: len(json.dumps(json.loads(file.read_text(encoding='utf-8'))['studio_state'][KEY]))
    assert history_of(out) * 20 < history_of(old)
    assert exact(steps(load_project(out).studio_state[KEY]), steps(data['studio_state'][KEY]))
    assert project_content_fingerprint(load_project(out)) == project_content_fingerprint(load_project(old))


def test_formal_save_and_recovery_file_agree_and_reuse_their_text(path, tmp_path):
    project, _owner, _stack, _page = edited(path)
    revision = revision_of(project)
    out, phases = save_project_revision(revision, tmp_path/'formal.2byteproj', compact=True)
    auto, _phases = save_autosave_revision(revision, out, tmp_path/'auto')
    sidecar = json.loads(auto.with_name(auto.stem + '.fingerprint.json').read_text(encoding='utf-8'))
    formal = load_project(out)
    assert sidecar['content_fingerprint'] == project_content_fingerprint(formal)
    assert project_content_fingerprint(load_project(auto)) == sidecar['content_fingerprint']
    assert exact(steps(load_project(auto).studio_state[KEY]), steps(formal.studio_state[KEY]))


def test_background_shortening_changes_nothing_but_the_form(path):
    records = steps_of()
    raw = {f'n{i}': dict(parent='root', time=f't{i}', label='x', star=False,
                         delta=JournalRecords(JsonDelta(json.dumps(step, ensure_ascii=False).encode())))
           for i, step in enumerate(records)}
    graph = dict(head='n5', nodes=raw)
    held = [node['delta'] for node in raw.values()]
    answers = iter([None, 'busy'])
    calls = []

    def call(payload):
        calls.append(len(payload[0]))
        if next(answers, 'done') is None:
            return None                                     # the worker is writing a save
        return edit_journal.shorten_steps(pickle.loads(pickle.dumps(payload)))
    waiting = edit_journal.long_steps(graph)
    assert waiting == held
    history_compaction.BUSY_SECONDS, rest = 0.01, history_compaction.BUSY_SECONDS
    try:
        done, before, after = history_compaction.compact(waiting, [], lambda: True, call)
    finally:
        history_compaction.BUSY_SECONDS = rest
    assert done == 6 and after * 20 < before and calls[0] == calls[1] == 6
    assert [node['delta'] for node in raw.values()] == held     # the same objects, in place
    assert exact([list(step) for step in held], records)
    assert edit_journal.long_steps(graph) == []


def test_background_shortening_stops_with_its_project():
    graph = graph_of(steps_of())
    waiting = edit_journal.long_steps(graph)
    alive = iter([True, False])
    done, *_ = history_compaction.compact(waiting, [], lambda: next(alive, False), lambda payload: None)
    assert done == 0 and all(step.short is None for step in waiting)


def test_two_writers_shortening_the_same_step_do_not_break_a_third(tmp_path):
    graph = graph_of(steps_of())
    keys = sorted(graph['nodes'], reverse=True)
    first, second = (graph['nodes'][key]['delta'] for key in keys[:2])
    library = Library()
    one = pack(first.expand(), library)
    library.add(one.own)
    two = pack(second.expand(), library)
    assert two.own is None
    second.settle(two)                                      # points at the shapes of ``one`` ...
    other = pack([*first.expand()], Library([compact_history.Shapes.of(['1'])]))
    first.settle(PackedStep(other.data, other.count, (alt := compact_history.stand_alone(other)).sources, alt.own))
    saved = json.loads(json.dumps(saved_graph(graph)))      # ... which this file may not hold
    assert exact([node['delta'] for node in plain_graph(edit_journal.readable(saved))['nodes'].values()], steps_of())
