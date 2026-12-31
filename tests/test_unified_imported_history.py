"""An unvisited original branch must not accept a substituted edge."""
import json
from dataclasses import replace

import pytest

from tests.test_unified_projection import bound
from twobyteasr.projects.edit_journal import KEY, JournalRecords, JsonDelta, JournalFreezer
from twobyteasr.projects.studio_revisions import FrozenMap, freeze_json, thaw_json
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.projects.unified_document import bind, release


def _delta(text):
    return [[['cues', 0, 'text'], ['alpha'], [text]]]


def _graph(delta):
    return dict(head='root', nodes={'future': dict(parent='root', delta=delta, label='old')})


def test_unvisited_same_key_parent_and_delta_cannot_be_replaced(bound):
    page, project, _ = bound
    release(project)
    project.studio_state[KEY] = _graph(_delta('before'))
    core = bind(project)
    snap = capture_manual_save(page, project, 1)
    for field, value in (('parent', 'other'), ('delta', _delta('altered')), ('rust_fields_v1', True)):
        state = thaw_json(snap.studio_state)
        state[KEY]['nodes']['future'][field] = value
        with pytest.raises(RuntimeError, match='nodes.future'):
            core.pin(replace(snap, studio_state=freeze_json(state)))
    project.studio_state[KEY]['nodes']['future']['delta'] = _delta('replaced')
    with pytest.raises(RuntimeError, match='nodes.future'):
        core.checkout('future')
    assert core.head == 'root'
    assert core.client.request('get', id='cue:a')['text'] == 'alpha'


def test_unvisited_detached_block_no_json_expansion(bound, monkeypatch):
    page, project, _ = bound
    release(project)
    source = JsonDelta(json.dumps(_delta('original' * 8000)).encode())
    held = JournalRecords(source)
    project.studio_state[KEY] = _graph(held)
    monkeypatch.setattr(JournalRecords, 'expand', lambda _: pytest.fail('expanded history'))
    monkeypatch.setattr(JsonDelta, 'records', lambda _: pytest.fail('decoded JSON'))
    core = bind(project)
    snap = capture_manual_save(page, project, 1)
    state = dict(snap.studio_state.items)
    core.pin(snap)                          # nothing changed: nothing is read
    monkeypatch.undo()
    different = _graph(JournalRecords(JsonDelta(json.dumps(_delta('replaced')).encode())))
    state[KEY] = JournalFreezer().freeze(different)
    with pytest.raises(RuntimeError, match='nodes.future'):
        core.pin(replace(snap, studio_state=FrozenMap(tuple(state.items()))))
    held.parts = (JsonDelta(b'[]'),)
    with pytest.raises(RuntimeError, match='nodes.future'):
        core.pin(snap)


def _ways(records):
    from twobyteasr.projects.edit_journal import compact_node, shorten, Library
    plain = lambda: json.loads(json.dumps(records))
    packed = compact_node(dict(delta=plain()))['delta']
    short = JournalRecords(*packed.parts)
    short.settle(shorten(short, Library(()))[0], checked_parts=short.parts)
    assert short.short is not None
    return dict(plain=plain(), file=JournalRecords(JsonDelta(json.dumps(records).encode())), packed=packed, short=short,
                saved=json.loads(json.dumps([short.short.record()])),
                wrapped_saved=JournalRecords(JsonDelta(json.dumps([short.short.record()]).encode())))


@pytest.mark.parametrize('before', ['plain', 'file', 'packed', 'short', 'saved', 'wrapped_saved'])
def test_a_step_packed_anew_is_still_the_same_step(bound, before):
    """2026-12-26: the history is built again once the captions are at rest. The proof was of the bytes a step was
    packed in, so its own history was refused from then on and the project could not be saved any more."""
    page, project, _ = bound
    release(project)
    records = [[['cues', i, 'start_ms'], [i * 100], [i * 100 + 50]] for i in range(500)]
    altered = json.loads(json.dumps(records))
    altered[321][2] = [7]
    project.studio_state[KEY] = _graph(_ways(records)[before])
    core = bind(project)
    snap = capture_manual_save(page, project, 1)

    def pinned(delta, **more):
        state = dict(snap.studio_state.items)
        graph = _graph(delta)
        graph['nodes']['future'].update(more)
        state[KEY] = JournalFreezer().freeze(graph)
        core.pin(replace(snap, studio_state=FrozenMap(tuple(state.items()))))
    for name, delta in _ways(records).items():
        pinned(delta)
        with pytest.raises(RuntimeError, match='nodes.future'):
            pinned(_ways(altered)[name])
        with pytest.raises(RuntimeError, match='nodes.future'):
            pinned(delta, parent='other')
        pinned(delta)


def test_verified_compaction_preserves_the_original_proof(bound, monkeypatch):
    from twobyteasr.projects import history_compaction
    from twobyteasr.projects.edit_journal import shorten_steps
    from twobyteasr.projects.compact_history import PackedStep
    page, project, _ = bound
    release(project)
    records = [[['cues', i, 'start_ms'], [i * 100], [i * 100 + 50]] for i in range(500)]
    held = JournalRecords(JsonDelta(json.dumps(records).encode()))
    project.studio_state[KEY] = _graph(held)
    core = bind(project)
    snap = capture_manual_save(page, project, 1)
    assert history_compaction.compact([held], [], lambda: True, shorten_steps)[0] == 1
    monkeypatch.setattr(PackedStep, 'records', lambda _: pytest.fail('unpacked step'))
    core.pin(snap)
    held.short.data += b'!'
    with pytest.raises(RuntimeError, match='nodes.future'):
        core.pin(snap)


def test_already_admitted_packed_edge_rechecks_bytes_without_decoding(bound, monkeypatch):
    from twobyteasr.projects.compact_history import pack, PackedStep
    page, project, core = bound
    before = project.generation_metadata['independent_asr_runs']
    delta = [[['generation_metadata', 'independent_asr_runs'], [before], []]]
    core.commit('root', 'accepted', delta)
    del project.generation_metadata['independent_asr_runs']
    held = JournalRecords(pack(delta))
    assert held.short is not None
    project.studio_state[KEY] = dict(head='accepted', nodes={
        'accepted': dict(parent='root', delta=held, rust_fields_v1=True)})
    snap = capture_manual_save(page, project, 1)
    monkeypatch.setattr(PackedStep, 'records', lambda _: pytest.fail('decoded cached step'))
    core.pin(snap)
    held.short.data = b'bad'
    with pytest.raises(RuntimeError, match='nodes.accepted'):
        core.pin(snap)
