"""Exercise real Studio publication, command journalling and formal-save paths."""
import pickle

import pytest
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

from twobyteasr.projects import recognition_evidence_store as evidence
from twobyteasr.projects.project_open_preparation import prepare
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, SubtitleProject, load_project, save_project, save_project_revision,
)
from twobyteasr.studio.history_drawer_ui import HistoryStack, _capture, _diff, _prepare

RUNS = 'independent_asr_runs'
ORIGINAL = [{'raw': '甲' * 50000}]


@pytest.fixture
def sample(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(
        StudioMedia('', duration_ms=70000),
        cues=[StudioCue(str(i), i*1000, i*1000+650, '正文') for i in range(70)],
        generation_metadata={RUNS: ORIGINAL, 'notes': ['a']})
    path = save_project(project, tmp_path / 'source.2byteproj')
    reads = []
    reader = evidence.read_field

    def traced(folder, ref):
        reads.append(ref['file'])
        return reader(folder, ref)

    monkeypatch.setattr(evidence, 'read_field', traced)
    yield load_project(path), reads


def test_open_pin_and_save_copy(sample, tmp_path):
    project, reads = sample
    prepare(project)
    bind_studio_reader(project)
    owner = vars(project)['_formal_owner']
    assert owner.studio_bound and not owner.legacy
    project.generation_metadata['notes'].append('b')
    pinned = pickle.loads(pickle.dumps(owner.pin(project)))
    assert not reads
    target = tmp_path / 'copy' / 'copy.2byteproj'
    save_project_revision(pinned, target, compact=True)
    assert not reads
    assert load_project(target).generation_metadata[RUNS] == ORIGINAL
    project.generation_metadata[RUNS][0]['raw'] = 'changed'
    assert pinned.to_payload()['generation_metadata'][RUNS] == ORIGINAL
    assert owner.pin(project).to_payload()['generation_metadata'][RUNS] == [{'raw': 'changed'}]


def test_range_command_history_checkout(sample):
    from twobyteasr.recognition.range_recognition import RangePayload, splice_range, history_entry
    from twobyteasr.timeline.range_replace import ReplaceRangeCuesCommand
    project, reads = sample
    page = QObject()
    page.project = project
    stack = HistoryStack(page)
    payload = RangePayload(1000, 2000, cues=[StudioCue('new', 1100, 1800, '更新')])
    plan = splice_range(project, (1000, 2000), payload, foreign_speakers=False)
    stack.push(ReplaceRangeCuesCommand(project, plan, history_entry(plan)))
    assert project.cues[1].text == '更新'
    stack.undo()
    assert project.cues[1].text == '正文'
    stack.redo()
    graph = stack.graph
    assert not reads
    restored = _prepare(project, graph, graph['head'], 'root')
    assert restored['cues'][1].text == '正文'
    assert not reads
    assert project.generation_metadata[RUNS] == ORIGINAL


def test_real_evidence_mutation_recorded_and_reversible(sample):
    project, reads = sample
    before = _capture(project)
    assert not reads
    project.generation_metadata[RUNS][0]['raw'] = 'edited'
    delta = _diff(before, _capture(project))
    assert delta == [[['generation_metadata', RUNS, 0, 'raw'], [ORIGINAL[0]['raw']], ['edited']]]
    graph = {'nodes': {'a': {'parent': 'root', 'delta': delta}}}
    assert _prepare(project, graph, 'a', 'root')['generation_metadata'][RUNS] == ORIGINAL


def test_missing_envelope_blocks_save_without_overwriting(sample, tmp_path):
    project, reads = sample
    prepare(project)
    bind_studio_reader(project)
    pinned = vars(project)['_formal_owner'].pin(project)
    target = tmp_path / 'source.2byteproj'
    original = target.read_bytes()
    next(tmp_path.glob('recognition_evidence.*.json.gz')).unlink()
    with pytest.raises(OSError):
        save_project_revision(pinned, target, compact=True)
    assert target.read_bytes() == original
    assert not reads


def test_published_compatibility_command(sample):
    from twobyteasr.projects.project_snapshot import document_snapshot
    project, reads = sample
    prepare(project)
    bind_studio_reader(project)
    before = _capture(project)
    project.generation_metadata['notes'].append('b')
    delta = _diff(before, _capture(project))
    assert delta == [[['generation_metadata', 'notes'], [], ['b'], 1]]
    snapshot = document_snapshot(project)
    assert not reads
    assert snapshot.generation_metadata[RUNS] == ORIGINAL


def test_qc_wire_omits_history_without_affecting_concurrent_save(sample, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
    from twobyteasr.timeline.caption_revision_wire import qc_transport
    original, reads = sample
    marker = 'journal-marker-' * 22000
    original.studio_state[EDIT_JOURNAL_KEY] = {'head': 'a', 'nodes': {
        'a': dict(parent='root', label=marker, delta=[[['report_path'], [''], ['file']]])}}
    path = save_project(original, tmp_path / 'journal.2byteproj')
    reads.clear()
    project = prepare(load_project(path, defer_caption_index=True))
    bind_studio_reader(project)
    project.generation_metadata['notes'].append('edited')
    store = project._prepared_open[4]
    pinned = vars(project)['_formal_owner'].pin(project)
    with ThreadPoolExecutor(max_workers=1) as worker, qc_transport():
        full = worker.submit(pickle.dumps, pinned).result(timeout=3)
        qc = pickle.dumps(store.qc_snapshot())
    assert marker.encode() not in qc and marker.encode() in full
    assert b'recognition_evidence.' not in qc
    payload = pickle.loads(qc).to_payload()
    assert RUNS not in payload['generation_metadata']
    assert payload['generation_metadata']['notes'] == ['a', 'edited']
    assert EDIT_JOURNAL_KEY not in payload['studio_state']
    assert not reads
    saved = pickle.loads(full).to_payload()
    assert saved['studio_state'][EDIT_JOURNAL_KEY]['nodes']['a']['label'] == marker
    assert saved['generation_metadata'][RUNS] == ORIGINAL

def test_manual_value_fence_is_stable_but_catches_nested_writes():
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    cue=StudioCue("c", 0, 950, "正文", appearance_override={"tags":["原来"]})
    project=SubtitleProject(StudioMedia("",duration_ms=1000),cues=[cue])
    store=StudioRevisionStore(project)
    old=store.persistence.cues[0]
    also=cue.appearance_override["tags"]
    assert store.manual_save_cues()[0] is old
    also.append("后来")
    new=store.manual_save_cues()[0]
    assert new is not old and new!=old
    assert old.to_dict()["appearance_override"]["tags"]==["原来"]


def test_reader_keeps_integer_precision_even_at_a_block_seam(tmp_path):
    import json
    from twobyteasr.projects.project_read_cache import parse_document, _thaw
    path=tmp_path/"numbers.json"
    for number in [9999999999999999999,10**21,-(10**19),-(10**20)]:
        raw=b'{"mtime_ns":'+b' '*(1024*1024-22)+str(number).encode()+b'}'
        path.write_bytes(raw)
        value=_thaw(parse_document(path)[0])
        assert type(value["mtime_ns"]) is int and value==json.loads(raw)
