"""Exact Rust persistence proofs. Run via scripts/unified_sandbox.py."""
from dataclasses import replace
import os
from types import SimpleNamespace

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY, freeze_json, thaw_json
from twobyteasr.projects.studio_save import _capture_projection, capture_manual_save
from twobyteasr.projects.unified_background import capture_background
from twobyteasr.projects.unified_document import bind, release, verify_export
from tests.test_unified_native_lifecycle import edge, shell


@pytest.fixture
def bound(monkeypatch):
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('requires private unified sandbox and release worker')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    project = SubtitleProject(
        StudioMedia('movie.mp4', duration_ms=1000, width=320, height=180),
        cues=[StudioCue('a', 100, 900, 'alpha')],
        studio_state={'future': {'value': True}, 'manual_caption_text': {'a': 'alpha'}},
        generation_metadata={'glossary_review_jobs': {'a': {'value': 1}}, 'future': {'值': [1e-7, 1e20, 1e-5, -0.0, True, None]},
                             'independent_asr_runs': {'text': '資料' * 12000}},
        original_outputs={'text': 'a.txt'}, report_path='report.txt',
        edit_history=[{'action': 'import'}], asr_evidence={'raw': {'text': 'word' * 20000}})
    project.validate()
    core = bind(project)
    try:
        yield SimpleNamespace(), project, core
    finally:
        release(project)


def test_no_hidden_fields_can_bypass_a_pin(bound):
    page, project, core = bound
    snap = _capture_projection(page, project, 0)
    ticket = core.freeze()
    root = ticket.read()
    assert {'asr_evidence', 'edit_history', 'original_outputs'}.isdisjoint(root)
    core.pin(snap, root=root)
    for field, value in (
        ('studio_state', {**project.studio_state, 'manual_caption_text': {'a': 'other'}}),
        ('studio_state', {**project.studio_state, 'manual_caption_text': {'a': True}}),
        ('studio_state', {'future': {'value': True}}),
        ('studio_state', {**project.studio_state, 'locked_speakers': None}),
        ('generation_metadata', {'future': project.generation_metadata['future']}),
        ('generation_metadata', {**project.generation_metadata, 'glossary_review_jobs': {'a': {'value': True}}}),
        ('asr_evidence', {}), ('edit_history', []), ('original_outputs', {}),
        ('report_path', ''), ('project_id', 'other'), ('schema_version', True), ('created_at', 'x'),
    ):
        with pytest.raises(RuntimeError, match=field):
            core.pin(replace(snap, **{field: freeze_json(value)}), root=root)
    core.pin(snap, root=root)
    # Nobody listed this entry. It is saved as the editor has it, and no save is refused over it.
    held = core.pin(replace(snap, studio_state=freeze_json({**project.studio_state, 'future': {'value': 2}})), root=root)
    assert thaw_json(held.studio_state)['future'] == {'value': 2}
    with pytest.raises(RuntimeError, match='persistence_sha256'):
        core.pin(snap, root={})


def test_borrowed_mutation_rejected_by_all_writers(bound):
    page, project, _ = bound
    first = capture_background(page, project, 1)
    project.asr_evidence['raw']['text'] = 'modified after freeze'
    assert thaw_json(first.resolve().asr_evidence)['raw']['text'] == 'word' * 20000
    with pytest.raises(RuntimeError, match='asr_evidence'):
        capture_background(page, project, 2).resolve()
    with pytest.raises(RuntimeError, match='asr_evidence'):
        capture_manual_save(page, project, 3)
    with pytest.raises(RuntimeError, match='asr_evidence'):
        verify_export(project)


def test_allow_view_changes_but_not_a_fake_history_head(bound):
    page, project, _ = bound
    project.studio_state.update(playhead_ms=500, zoom=2.0)
    snap = capture_manual_save(page, project, 1)
    assert thaw_json(snap.studio_state)['playhead_ms'] == 500
    project.studio_state[EDIT_JOURNAL_KEY] = {'head': 'forged', 'nodes': {}}
    with pytest.raises(RuntimeError, match=EDIT_JOURNAL_KEY):
        capture_manual_save(page, project, 2)


def test_altering_an_inactive_edge_or_dropping_its_anchor_blocks_save(shell):
    page, core = shell
    edge(page, core)
    left = core.head
    saved_left = capture_background(page, page.project, 1)
    page.undo_stack.undo()
    edge(page, core, 0, 500)
    assert left != core.head
    snapshot = capture_manual_save(page, page.project, 2)
    assert saved_left.resolve().cues[0].start_ms == 58000
    assert snapshot.cues[0].start_ms == 59500
    for kind in ('parent', 'delta', 'rust_fields_v1', 'remove', 'add', 'anchor'):
        state = thaw_json(snapshot.studio_state)
        graph = state[EDIT_JOURNAL_KEY]
        nodes = graph['nodes']
        if kind == 'parent':
            nodes[left]['parent'] = core.head
        elif kind == 'delta':
            nodes[left]['delta'][0][2][0] += '!'
        elif kind == 'rust_fields_v1':
            nodes[left][kind] = True
        elif kind == 'remove':
            del nodes[left]
        elif kind == 'add':
            nodes['wrong'] = nodes[left]
        else:
            del graph['rust_anchor_v1']
        with pytest.raises(RuntimeError, match=EDIT_JOURNAL_KEY):
            core.pin(replace(snapshot, studio_state=freeze_json(state)))
    core.pin(snapshot)


def test_checked_history_can_be_saved_again_without_inflating_delta(bound, monkeypatch):
    from twobyteasr.projects.edit_journal import JournalRecords
    page, project, core = bound
    before = project.generation_metadata['independent_asr_runs']
    delta = [[['generation_metadata', 'independent_asr_runs'], [before], []]]
    core.commit('root', 'one', delta)
    del project.generation_metadata['independent_asr_runs']
    project.studio_state[EDIT_JOURNAL_KEY] = dict(head='one', nodes={
        'one': dict(parent='root', delta=JournalRecords.of(delta), rust_fields_v1=True)})
    snap = capture_manual_save(page, project, 1)
    monkeypatch.setattr(JournalRecords, 'expand', lambda _: pytest.fail('expanded unchanged history'))
    assert core.pin(snap).project_id == project.project_id


def test_initial_borrowed_serialization_matches_legacy_caption_banks(bound, monkeypatch):
    import orjson
    from tests.test_native_projection import opened
    from twobyteasr.projects.save_ownership import access
    from twobyteasr.projects.unified_document import _initial_bytes
    from twobyteasr.studio.history_drawer_ui import FIELDS, _plain
    project = opened(monkeypatch, words=True)
    with access(project):
        expected = {name: _plain(project, name) for name in FIELDS}
    data = orjson.loads(_initial_bytes(project))
    assert data['studio_state']['caption_timeline']['instances']['c0']['words']
    assert {name: data[name] for name in FIELDS} == expected
    assert not project._formal_owner.legacy


def test_initial_archives_stay_lazy_and_corrupt_content_is_rejected(bound, tmp_path):
    import orjson
    from twobyteasr.projects.studio_project import save_project, load_project
    from twobyteasr.projects.unified_document import _initial_bytes
    page, project, core = bound
    # The old format is written from a copy: a project with a writer is saved by the writer alone.
    path = save_project(SubtitleProject.from_dict(project.to_dict()), tmp_path / 'attachments.2byteproj')
    loaded = load_project(path, apply_annotations=False)
    folder, manifest = vars(loaded)['_external_asr']
    data = orjson.loads(_initial_bytes(loaded))
    assert data['asr_evidence'] == project.asr_evidence
    assert data['generation_metadata'] == project.generation_metadata
    assert vars(loaded)['_external_asr'] == (folder, manifest)
    assert 'independent_asr_runs' in vars(loaded)['generation_metadata'].refs
    (folder / manifest['file']).write_bytes(b'corrupt')
    with pytest.raises(ValueError, match='证据'):
        _initial_bytes(loaded)


def test_compact_managed_save_reuses_only_verified_archives(bound, tmp_path, monkeypatch):
    import orjson
    from twobyteasr.projects import recognition_evidence_store as evidence
    from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
    from twobyteasr.projects.studio_project import load_project, save_project_revision
    from twobyteasr.projects.studio_revisions import FieldChanges, FrozenBlob
    from twobyteasr.projects.studio_project import release_formal_cache
    _, project, _ = bound
    managed = SubtitleProject.from_dict(project.to_dict())
    own_loaded_project(managed)
    bind_studio_reader(managed)
    path = tmp_path / 'compact.2byteproj'
    bind(managed)
    try:
        revision = capture_background(SimpleNamespace(), managed, 2).resolve()
        assert isinstance(revision.generation_metadata, FieldChanges)
        calls = []
        prepare = evidence.prepare_evidence

        def count(request):
            calls.append(None)
            return prepare(request)

        monkeypatch.setattr(evidence, 'prepare_evidence', count)
        save_project_revision(revision, path, compact=True)
        first = orjson.loads(path.read_bytes())
        manifest = first[evidence.KEY]['fields']
        assert set(manifest) == {'asr_evidence', 'independent_asr_runs'}
        save_project_revision(revision, path, compact=True)
        assert len(calls) == 1
        assert orjson.loads(path.read_bytes()) == first
        (path.parent / manifest['independent_asr_runs']['file']).write_bytes(b'damaged')
        save_project_revision(revision, path, compact=True)
        assert len(calls) == 2
        assert load_project(path, apply_annotations=False).generation_metadata == thaw_json(revision.generation_metadata)
        changed = replace(revision, asr_evidence=FrozenBlob.capture({'data': 'x' * 90000}))
        save_project_revision(changed, path, compact=True)
        assert len(calls) == 3
        assert load_project(path, apply_annotations=False).asr_evidence == thaw_json(changed.asr_evidence)
    finally:
        release(managed)
        release_formal_cache(path)
