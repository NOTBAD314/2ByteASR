"""Reopen the exact Studio delta on the document worker, including rejection paths."""
from types import SimpleNamespace
from time import monotonic, sleep

import pytest

from scripts.verify_document_matched import fixture
from tests.test_unified_native_lifecycle import shell
from twobyteasr.projects.document_read import published_root, read_fields, read_records_only
from twobyteasr.projects.save_ownership import own_loaded_project, bind_studio_reader
from twobyteasr.projects.studio_project import SubtitleProject, load_project, save_project_revision
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.projects.unified_document import bind, release, verify_export
from twobyteasr.studio.batch_edit_commit import adopt
from twobyteasr.studio.batch_edit_preview import Preview
from twobyteasr.studio.batch_edit_projection import BilingualPlan
from twobyteasr.studio.batch_edit_rules import Rule
from twobyteasr.studio.batch_edit_source import Scope
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.subtitle_rules import subtitle_translation as st


def setup(shell, *, overlap=False, evidence=False):
    page, _ = shell
    release(page.project)
    data = fixture('movie.mp4', 120, 3)
    for i, row in enumerate(data['cues']):
        row.update(start_ms=i*800, end_ms=i*800+450, text=f'Line {i}', original_text=f'Line {i}')
    if overlap:
        data['cues'][0]['end_ms'] = 950
    if evidence:
        data['studio_state']['term_word_overrides'] = {
            'c0': {'text': 'Line 0', 'words': [{'text': 'Line', 'start_ms': 0, 'end_ms': 170}]}}
    records = {'c'+str(i): st._record(f'Hero {i}', f'Line {i}', target='en', origin='ai')
               for i in range(len(data['cues']))}
    records['c1'].update(origin='manual', text='', cleared=True)
    records['c2'].update(origin='manual')
    data['generation_metadata'] = dict(
        language={'code': 'zh'}, translations={k: v['text'] for k, v in records.items() if v['text']},
        translation_records={'version': 1, 'target': 'en', 'records': records, 'history': []})
    page.project = p = SubtitleProject.from_dict(data)
    own_loaded_project(p)
    bind_studio_reader(p)
    page.undo_stack = HistoryStack(page)
    page.session = SimpleNamespace(project=p, undo_stack=page.undo_stack)
    page._changed = lambda: None
    page.selected_cue_ids = lambda: ['c0', 'c1', 'c2', 'c60', 'c119']
    return page, bind(p)


def preview(page, *, layer='both'):
    run = Preview(page, [Rule('literal', 'Line', 'Text'), Rule('literal', 'Hero', 'Heroine')],
                  scope=Scope(layer=layer, selected=frozenset(page.selected_cue_ids())))
    deadline = monotonic() + 10
    while run.pump(page):
        assert monotonic() < deadline
        sleep(.001)
    assert run.can_apply, run.error
    return run


@pytest.mark.parametrize('layer,overlap', [('both', False), ('translation', False), ('original', False), ('both', True)])
def test_mixed_delta_agrees_with_the_full_editor_and_reopens(shell, tmp_path, layer, overlap):
    page, writer = setup(shell, overlap=overlap)
    p, stack = page.project, page.undo_stack
    before = writer.client.request('studio_snapshot')
    plan = preview(page, layer=layer)
    assert published_root(p) is not None
    source = {c.line.target.cue_id: c.result.after for c in plan.selected() if c.line.target.storage == 'cue'}
    translations = {c.line.target.cue_id: (c.result.after, 'en') for c in plan.selected()
                    if c.line.target.storage == 'translation'}
    original = SubtitleProject.from_dict(before)
    if translations:
        _, expected = st.manual_batch_state(original, translations, source_values=source)
    assert len(source) in (0, 5) and len(translations) in (0, 3)
    assert adopt(page, plan, confirmed=True) == len(source) + len(translations)
    assert stack.count() == 1 and published_root(p) is not None
    if translations and not overlap:
        assert BilingualPlan in stack.command(0).kinds
    verify_export(p)
    after = writer.client.request('studio_snapshot')
    assert after != before
    if translations:
        records = after['generation_metadata']['translation_records']['records']
        for key in translations:
            wanted = expected['translation_records']['records'][key]
            assert {k:v for k,v in records[key].items() if k != 'updated_at'} == {
                k:v for k,v in wanted.items() if k != 'updated_at'}
        for key in records.keys() - translations.keys():
            assert records[key] == before['generation_metadata']['translation_records']['records'][key]
    for row in after['cues']:
        old = before['cues'][int(row['id'][1:])]
        assert row['text'] == source.get(row['id'], old['text'])
        for field in ('original_text', 'evidence_refs', 'start_ms', 'end_ms', 'speaker_id'):
            assert row[field] == old[field]
    stack.undo()
    assert before == writer.client.request('studio_snapshot') and published_root(p) is not None
    verify_export(p)
    stack.redo()
    assert after == writer.client.request('studio_snapshot') and published_root(p) is not None
    verify_export(p)
    if translations:
        assert st.translation_revisions(p)['c0'] == 3
    path, _ = save_project_revision(capture_manual_save(page, p, 3), tmp_path/'reopen.2byteproj', compact=True)
    reopened = load_project(path, apply_annotations=False)
    bind_studio_reader(reopened)
    try:
        other = bind(reopened)
        assert other.head == writer.head
        verify_export(reopened)
        assert [r.text for r in read_records_only(reopened)] == [r['text'] for r in after['cues']]
        meta = read_fields(reopened, 'generation_metadata')
        assert meta['translation_records']['records']['c1']['cleared'] and 'c1' not in meta['translations']
        other.checkout('root')
        assert other.client.request('studio_snapshot')['cues'] == before['cues']
    finally:
        release(reopened)


def test_rejected_delta_never_publishes_a_subset(shell, monkeypatch):
    page, writer = setup(shell)
    before = writer.client.request('studio_snapshot')
    plan = preview(page)
    commit = writer.commit

    def refuse(parent, target, delta, decision):
        return commit(parent, target, [*delta, [['cues', 4, 'text'], ['wrong'], ['do not write']]], decision)

    monkeypatch.setattr(writer, 'commit', refuse)
    with pytest.raises(RuntimeError):
        adopt(page, plan, confirmed=True)
    assert not page.undo_stack.count() and writer.head == 'root'
    assert before == writer.client.request('studio_snapshot')
    assert not st.translation_revisions(page.project)
    verify_export(page.project)


def test_many_translation_neighbourhoods_equal_the_full_editor_with_interleaved_tracks(shell):
    page, _ = shell
    release(page.project)
    data = fixture('movie.mp4', 1080, 180)
    data['speakers'] = [dict(id=f'S{i}', name=f'角色 {i}') for i in range(4)]
    records = {}
    for i, row in enumerate(data['cues']):
        row.update(start_ms=i*650, end_ms=i*650+350, text=f'Line {i}', speaker_id=f'S{i % 4}', original_text=f'Line {i}')
        records[row['id']] = st._record(f'Hero {i}', row['text'], target='en', origin='ai')
    data['generation_metadata'] = dict(language={'code': 'zh'},
        subtitle_imports={'tracks': {'S3': {'language': 'fr', 'role': 'translation'}}},
        translations={k:v['text'] for k,v in records.items()},
        translation_records={'version':1, 'target':'en', 'records':records, 'history':[]})
    page.project = p = SubtitleProject.from_dict(data)
    own_loaded_project(p)
    bind_studio_reader(p)
    page.undo_stack = HistoryStack(page)
    page.session = SimpleNamespace(project=p, undo_stack=page.undo_stack)
    page._changed = lambda: None
    page.selected_cue_ids = lambda: [f'c{i}' for i in (0, 1, 2, 4, 5, 6, 8, 9, 10, *range(32, 1080, 48), 1078)]
    writer = bind(p)
    before = writer.client.request('studio_snapshot')
    plan = preview(page)
    values = {k:f'Text {k[1:]}' for k in page.selected_cue_ids()}
    translations = {k:(f'Heroine {k[1:]}','en') for k in values}
    _, wanted = st.manual_batch_state(SubtitleProject.from_dict(before), translations, source_values=values)
    assert len(values) > 12 and adopt(page, plan, confirmed=True) == 2 * len(values)
    assert BilingualPlan in page.undo_stack.command(0).kinds
    after = writer.client.request('studio_snapshot')['generation_metadata']['translation_records']['records']
    for key in translations:
        for field in ('source_context_identity', 'source_neighbours', 'source_sha', 'previous', 'text'):
            assert after[key][field] == wanted['translation_records']['records'][key][field], (key,field)
    page.undo_stack.undo()
    assert writer.client.request('studio_snapshot') == before


@pytest.mark.parametrize('shuffled', [False, True])
def test_many_checked_targets_use_authoritative_rank_ids_without_per_row_tree_search(monkeypatch, shuffled):
    from twobyteasr.timeline.caption_interval_tree import CaptionTree
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.projects.unified_document import _targets

    rows = [StudioCue(f'key-{i:04}', (i//2)*600, (i//2)*600 + 400, 'A', speaker_id=f'S{i % 7}')
            for i in range(720)]
    if shuffled:
        rows = rows[225:] + rows[:225]
    tree = CaptionTree.capture(rows)
    p = SimpleNamespace(_caption_revision=SimpleNamespace(tree=tree), video_tracks=[SimpleNamespace(id='v')])
    changes = [[['cues', i, 'text'], ['A'], ['B']] for i in range(3, len(rows), 2)]
    order = [['cues', i, rows[i].id] for i in range(3, len(rows), 2)]
    video = [['video_tracks', 0, 'name'], ['x'], ['y']]
    calls = []
    at = CaptionTree.at_rank

    def counted(self, rank):
        calls.append(rank)
        return at(self, rank)

    monkeypatch.setattr(CaptionTree, 'at_rank', counted)
    assert _targets(p, [*reversed(changes), changes[0], video]) == order + [['video_tracks', 0, 'v']]
    assert not calls
    assert _targets(p, [*changes, [['cues'], [], [], 1], video]) == [['video_tracks', 0, 'v']]
    assert _targets(p, [changes[0]]) == order[:1]
    assert _targets(p, []) == []


def test_original_only_does_not_retire_the_managed_document_when_word_evidence_exists(shell):
    page, writer = setup(shell, evidence=True)
    before = writer.client.request('studio_snapshot')
    plan = preview(page, layer='original')
    assert published_root(page.project) is not None and adopt(page, plan, confirmed=True) == 5
    after = writer.client.request('studio_snapshot')
    assert published_root(page.project) is not None
    assert after['studio_state']['term_word_overrides'] == before['studio_state']['term_word_overrides']
    assert after['generation_metadata'] == before['generation_metadata']
    page.undo_stack.undo()
    assert writer.client.request('studio_snapshot') == before and published_root(page.project) is not None
    page.undo_stack.redo()
    assert writer.client.request('studio_snapshot') == after and published_root(page.project) is not None


def test_dense_source_and_cached_table_keep_every_stable_id_and_manual_exception(shell, monkeypatch):
    from PySide6.QtCore import QPersistentModelIndex
    from twobyteasr.studio import batch_edit_projection as projection
    from twobyteasr.studio.published_caption_edit import install_table_root
    from twobyteasr.studio.studio_cue_table import CueTableModel
    from twobyteasr.studio.field_batches import _rows

    page, _ = shell
    release(page.project)
    data = fixture('movie.mp4', 360, 80)
    for i, row in enumerate(data['cues']):
        row.update(start_ms=i * 800, end_ms=i * 800 + 480,
                   original_text=row['text'], speaker_id=f'S{i % 4}')
    data['speakers'] = [dict(id=f'S{i}', name=f'演员 {i}') for i in range(4)]
    data['studio_state'].update(manual_caption_text={'c12': 'Line 12'}, locked_cue_ids=['c13'],
                                term_word_overrides={'c0': {'text':'Line 0', 'words':[]}})
    page.project = p = SubtitleProject.from_dict(data)
    own_loaded_project(p)
    bind_studio_reader(p)
    page.undo_stack = stack = HistoryStack(page)
    page.session = SimpleNamespace(project=p, undo_stack=stack)
    page._changed = lambda: None
    page.selected_cue_ids = lambda: [f'c{i}' for i in range(360)]
    writer = bind(p)
    model = CueTableModel(p)
    levels = []
    model.layoutChanged.connect(lambda *_: levels.append('layout'))
    model.modelReset.connect(lambda: levels.append('reset'))
    model.dataChanged.connect(lambda a,b,*_: levels.append((a.row(), b.row())))
    held = [QPersistentModelIndex(model.index(i, 3)) for i in range(360)]
    actual = projection.source_fields
    seen = []

    def compare(root, cmd, manual):
        result = actual(root, cmd, manual)
        def values(texts, overrides):
            return {key: {'text': text, 'appearance_override': overrides[key]} for key,text in texts.items()}
        baseline = _rows(root, values(cmd.before,cmd.appearance_before),
                         values(cmd.after,cmd.appearance_after), repaint=False)
        assert result is not None and result[0] == baseline
        seen.append(len(result[0]))
        return result

    monkeypatch.setattr(projection, 'source_fields', compare)
    plan = preview(page, layer='original')
    before = writer.client.request('studio_snapshot')
    changed = {r.line.target.cue_id for r in plan.selected()}
    assert len(changed) == 358 and adopt(page, plan, confirmed=True) == 358
    assert seen and stack.count() == 1
    for active in (True, False, True):
        if levels:
            stack.redo() if active else stack.undo()
        root = published_root(p)
        assert root is not None
        assert install_table_root(model, root, ids=changed)
        assert levels[-1] == (0, 359) and all(isinstance(v, tuple) for v in levels)
        for i, index in enumerate(held):
            assert index.isValid() and index.row() == i
            row = model.cue_at(index.row())
            assert row.id == f'c{i}'
            assert row.text == (f'Text {i}' if active and row.id in changed else f'Line {i}')
        verify_export(p)
        if not active:
            assert writer.client.request('studio_snapshot') == before
    assert read_fields(p,'studio_state')['term_word_overrides']['c0']['text'] == 'Line 0'
