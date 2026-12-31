"""Structural checks for the reader, managed revisions and the two save formats."""
import gc
import json
import pickle
import weakref
from dataclasses import replace

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects import edit_journal, project_read_cache as cache, studio_project as disk
from twobyteasr.projects.document_read import field_map, read_cue_by_id
from twobyteasr.projects.edit_journal import KEY, JournalRecords, plain_graph, readable
from twobyteasr.projects.project_open_preparation import prepare
from twobyteasr.projects.project_snapshot import presentation_snapshot
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_revisions import FrozenBlob
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.timeline.caption_revision_wire import qc_transport
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


OLD = 'raw-journal-字🙂' * 3200
RECORDS = [[['cues', 0, 'text'], [OLD], ['新字']]]


@pytest.fixture
def source(tmp_path, monkeypatch, app):
    # The reference splitter is portable. Tests of the actual DLL are separate.
    monkeypatch.setenv('TUBAI_JOURNAL_MODE', 'python')
    monkeypatch.setattr(cache, '_read_large', cache.parse_document)
    path = tmp_path / '字幕.2byteproj'
    graph = dict(head='old', nodes={'old': dict(delta=RECORDS, parent='root',
                                                star=False, label='文字', time='t')})
    doc = disk.SubtitleProject(disk.StudioMedia('', duration_ms=100000), cues=[
        disk.StudioCue(str(i), i*1000, i*1000+800, '新字') for i in range(100)])
    doc.render_settings['_cue_domain'] = 'timeline'
    doc.studio_state[KEY] = graph
    # Deliberately noncanonical whitespace and Unicode escaping. Direct reuse
    # in a formal file is valid but would invalidate an autosave fingerprint.
    path.write_bytes(b' ' * (4*1024**2) + json.dumps(doc.to_dict(), indent=2).encode())
    yield path
    cache.release_open_bytes(path)


def managed(path):
    project = prepare(disk.load_project(path, defer_caption_index=True))
    bind_studio_reader(project)
    assert vars(project)['_formal_owner'].studio_bound
    return project


def test_deferred_and_plain_readers_share_bytes_only(source):
    first = disk.load_project(source, defer_caption_index=True)
    plain = cache.read_payload(source)
    plain['studio_state'][KEY]['nodes']['old']['delta'].clear()
    # Borrow before preparation must also yield the complete ordinary list.
    delta = first.studio_state[KEY]['nodes']['old']['delta']
    assert type(delta) is list and delta == RECORDS
    delta.clear()
    p = managed(source)
    assert isinstance(history.journal(p)['nodes']['old']['delta'], JournalRecords)
    assert history._prepare(p, history.journal(p), 'old', 'root')['cues'][0].text == OLD
    # A written step stays packed for every reader (2026-12-23): nobody can empty it in place.
    assert isinstance(p.studio_state[KEY]['nodes']['old']['delta'], JournalRecords)
    # What a save writes is the short form of the same step (``compact_history``).
    written = vars(p)['_formal_owner'].pin(p).to_payload()
    assert plain_graph(readable(written['studio_state'][KEY]))['nodes']['old']['delta'] == RECORDS
    detached = disk.SubtitleProject.from_dict(written, owned=True)
    assert plain_graph(readable(detached.studio_state[KEY]))['nodes']['old']['delta'] == RECORDS
    # The reader's cache shares the step's one body, so it now hands it out in either form.
    assert plain_graph(readable(cache.read_payload(source)['studio_state'][KEY]))['nodes']['old']['delta'] == RECORDS


def test_edit_preview_pin_and_formal_save_never_expand_old_node(source, tmp_path, monkeypatch):
    def forbidden(*args):
        pytest.fail('unrelated history node was expanded')

    with monkeypatch.context() as watch:
        watch.setattr(edit_journal.JsonDelta, 'records', forbidden)
        p = managed(source)
        owner = vars(p)['_formal_owner']
        store = p._prepared_open[4]
        p._studio_state_runtime.subscribe(store.consume)
        page = QWidget()
        page.project, page._revision_store = p, store
        stack = history.HistoryStack(page)
        before = owner.pin(p)
        view = presentation_snapshot(p, cue_ids={'2'})
        assert KEY not in view.studio_state and [c.id for c in view.cues] == ['2']
        stack.push(SetCueFieldsCommand(p, '2', {'text': '改字'}, 'Edit'))
        stack.undo()
        assert read_cue_by_id(p, '2').text == '新字'
        stack.redo()
        stack.star('old')
        assert not owner.legacy and len(history.journal(p)['nodes']) == 2
        with qc_transport():
            qc = pickle.loads(pickle.dumps(store.qc_snapshot()))
        assert KEY not in qc.to_payload()['studio_state']
        pin = pickle.loads(pickle.dumps(owner.pin(p)))
        after = disk.save_project_revision(pin, tmp_path / 'copy.2byteproj', compact=True)[0]
        p._studio_state_runtime.unsubscribe(store.consume)
    assert before.to_payload()['studio_state'][KEY]['nodes']['old']['star'] is False
    saved = disk.load_project(after)
    assert saved.cues[2].text == '改字'
    old = saved.studio_state[KEY]['nodes']['old']
    assert old['star'] is True and old['delta'] == RECORDS
    assert json.dumps(OLD) not in after.read_text('utf-8') and after.stat().st_size < len(OLD)


def test_noncanonical_formal_cache_cannot_contaminate_autosave(source, tmp_path):
    p = managed(source)
    pin = replace(vars(p)['_formal_owner'].pin(p), generation=12)
    disk.save_project_revision(pin, tmp_path / 'copy.2byteproj', compact=True)
    target, _ = disk.save_autosave_revision(pin, source, tmp_path, session_id='reader')
    payload = json.loads(target.read_bytes())
    assert plain_graph(readable(payload['studio_state'][KEY]))['nodes']['old']['delta'] == RECORDS
    assert disk.autosave_fingerprint_sidecar(target)['content_fingerprint'] == disk._content_fingerprint_payload(payload)
    disk.save_autosave_revision(replace(pin, generation=11), source, tmp_path, session_id='reader')
    assert json.loads(target.read_bytes())['autosave']['generation'] == 12
    disk.release_autosave_session('reader')


def test_text_edit_reuses_source_timeline_but_split_invalidates_it(source):
    from twobyteasr.timeline.managed_caption_split import prepare_split
    p = managed(source)
    owner = vars(p)['_formal_owner']
    page = QWidget()
    page.project = p
    stack = history.HistoryStack(page)
    stack.push(SetCueFieldsCommand(p, '3', {'text': '改字'}, 'Edit'))
    def timeline():
        return dict(field_map(owner.pin(p).studio_state).items)['caption_timeline']
    assert isinstance(timeline(), FrozenBlob)
    stack.push(prepare_split(p, '5', 5400, '新', '字', None))
    assert not isinstance(timeline(), FrozenBlob)
    stack.push(SetCueFieldsCommand(p, '8', {'text': '编辑'}, 'Edit'))
    assert not isinstance(timeline(), FrozenBlob)
    stack.undo()
    stack.undo()
    assert isinstance(timeline(), FrozenBlob)


def test_cache_does_not_keep_document_or_project_owner(source):
    from twobyteasr.projects.studio_session import StudioSession
    p = managed(source)
    ref = weakref.ref(p)
    owner = weakref.ref(vars(p)['_formal_owner'])
    session = StudioSession(project=p, project_path=source)
    writer = disk._formal_text_cache(source, compact=True)
    cached = weakref.ref(writer)
    history.journal(p)
    session.close('switch')
    # A writer may finish even after the page's lookup has been dropped.
    writer.finish()
    del writer, p
    gc.collect()
    assert ref() is None and owner() is None and cached() is None


def test_dense_word_proofs_are_packed_and_shared_render_inputs_stay_immutable():
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    proof = {'acoustic_word_spans': [{'text': 'A', 'at': 0.123}], 'language': 'zh'}
    cues = [disk.StudioCue(str(i), i*1000, i*1000+800, 'A',
                           appearance_override={'font_size': 32},
                           transform={'initial_layout': {'offset_y': 123}, 'display_timing_receipt': proof})
            for i in range(2)]
    p = disk.SubtitleProject(disk.StudioMedia('', duration_ms=2000), cues=cues)
    p.validate()
    a, b = StudioRevisionStore(p).persistence.cues
    assert a.appearance_override is b.appearance_override
    assert isinstance(dict(a.transform.items)['display_timing_receipt'], FrozenBlob)
    assert a.to_dict()['transform'] == cues[0].transform
    a.to_dict()['transform']['display_timing_receipt']['acoustic_word_spans'].clear()
    cues[0].transform['initial_layout']['offset_y'] = 12
    assert a.to_dict()['transform'] == b.to_dict()['transform']
    assert a.to_dict()['transform']['display_timing_receipt'] == proof


def test_drawer_preview_reads_a_prefix_and_replay_decodes_only_once(monkeypatch):
    records = [[['cues', i, 'text'], ['🙂'], ['甲乙丙']] for i in range(3000)]
    array = edit_journal.JsonDelta(json.dumps(records, ensure_ascii=False, indent=1).encode('utf-8'))
    delta = JournalRecords(array)
    calls = []
    decode = edit_journal.JsonDelta.records

    def tracked(self):
        calls.append(1)
        return decode(self)

    monkeypatch.setattr(edit_journal.JsonDelta, 'records', tracked)
    assert delta.preview(1) == records[:1] and delta.preview(60) == records[:60]
    assert not calls
    assert list(delta) == records and len(calls) == 1


def test_disk_strings_cannot_act_as_reader_tokens(tmp_path, monkeypatch):
    monkeypatch.setenv('TUBAI_JOURNAL_MODE', 'python')
    data = {'studio_state': {
        "('old',)": 'plain text',
        KEY: {'head': 'old', 'nodes': {'old': {'delta': RECORDS},
                                       'other': {'delta': '__tubai_0000'}}}}}
    path = tmp_path / 'marker.json'
    path.write_bytes(json.dumps(data).encode())
    packed, phases = cache.parse_document(path)
    assert phases['detached_nodes'] == 1
    assert cache._thaw(packed) == data
    state = cache._thaw(packed, defer_journal=True)['studio_state']
    assert state["('old',)"] == 'plain text'
    assert state[KEY]['nodes']['other']['delta'] == '__tubai_0000'


def test_resident_sender_inherits_only_the_callers_caption_scope(source):
    import time
    from types import SimpleNamespace
    from twobyteasr.system.resident_worker import ResidentWorker
    project = managed(source)
    root = vars(project)["_caption_revision"]
    sent = []
    connection = SimpleNamespace(send_bytes=lambda data: sent.append(bytes(data)))
    process = SimpleNamespace(is_alive=lambda:True)
    worker = ResidentWorker("caption-wire")
    with qc_transport():
        worker._send(connection,process,root,time.monotonic()+3)
    worker._send(connection,process,root,time.monotonic()+3)
    narrow,full = map(pickle.loads,sent)
    assert KEY not in narrow.state_blobs
    assert KEY in full.state_blobs
    assert len(sent[1])-len(sent[0]) > 400        # the step travels in its short form
    assert full.tree.get_by_id("0").text==narrow.tree.get_by_id("0").text
