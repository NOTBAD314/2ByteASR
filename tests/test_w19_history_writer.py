"""Use the actual Studio writer to check review isolation, rejection and persistence."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from scripts.verify_document_matched import fixture
from tests.test_unified_native_lifecycle import shell  # noqa: F401
from twobyteasr.glossary.proofread_retention import REVIEW_KEY
from twobyteasr.projects.document_read import published_root, read_fields, read_cues
from twobyteasr.projects.save_ownership import own_loaded_project, bind_studio_reader
from twobyteasr.projects.studio_project import SubtitleProject, load_project, save_project_revision
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.projects.unified_document import bind, release, verify_export
from twobyteasr.studio import rehearsal
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio.subtitle_text_targets import entry_lookup
from twobyteasr.studio.text_edit_submission import submit_text_changes
from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand


@pytest.fixture
def workspace(shell):
    page, _ = shell
    release(page.project)
    data = fixture('film.mp4', 80, 20)
    data['studio_state']['caption_timeline'] = dict(version=1, instances={
        'c6': {'words': [{'text': 'unchanged', 'start_ms': 6000, 'end_ms': 6300}]}})
    data['studio_state']['term_word_overrides'] = {
        'c6': {'text': 'Line 6', 'words': [{'text': 'Line 6', 'start_ms': 6000, 'end_ms': 6300}]}}
    data['studio_state'][REVIEW_KEY] = dict(version=1, round_id='W19', rows={
        cue['id']: dict(base=cue['text'], issues=[
            dict(reason='first', checked=False), dict(reason='second', checked=False)])
        for cue in data['cues']})
    page.project = project = SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    page.undo_stack = HistoryStack(page)
    page.session = SimpleNamespace(project=project, undo_stack=page.undo_stack)
    page._changed = lambda: None
    return page, bind(project)


def review(project):
    return read_fields(project, 'studio_state')[REVIEW_KEY]['rows']


def submit(page, values):
    p = page.project
    expected = entry_lookup(p, mode='original', cue_ids=values)
    records = {key: deepcopy(review(p)[key]) for key in values}
    for key, record in records.items():
        record['base'] = values[key]
        record['issues'][0]['checked'] = True
    return submit_text_changes(page, values, expected, label='校对', operation='manual_edit',
                               glossary_ids=[], review_receipt={'source': 'user_confirmed'}, proofread_records=records)


@pytest.mark.parametrize('keys', [('c5',), ('c5', 'c8')])
def test_history_and_save_keep_other_rows_and_multiple_proposals(workspace, keys, tmp_path, monkeypatch):
    page, writer = workspace
    p, stack = page.project, page.undo_stack
    original = writer.client.request('studio_snapshot')
    sizes = []
    mutate = BatchReplaceTextCommand._apply

    def apply(command, values):
        sizes.append((len(review(command.project)), len(read_cues(command.project))))
        mutate(command, values)

    monkeypatch.setattr(rehearsal, 'CHECK', False)
    monkeypatch.setattr(BatchReplaceTextCommand, '_apply', apply)
    result = submit(page, {key: f'corrected {key}' for key in keys})
    assert result.changed == set(keys), result.error
    assert sizes == [(1, 1) if len(keys) == 1 else (80, 80)]
    after = writer.client.request('studio_snapshot')
    assert published_root(p) is not None
    assert len(review(p)) == 80
    assert after['studio_state']['term_word_overrides']['c6'] == original['studio_state']['term_word_overrides']['c6']
    assert after['studio_state']['caption_timeline'] == original['studio_state']['caption_timeline']
    for key, item in review(p).items():
        if key in keys:
            assert item['issues'] == [dict(reason='first', checked=True), dict(reason='second', checked=False)]
            assert item['base'] == f'corrected {key}'
        else:
            assert item == original['studio_state'][REVIEW_KEY]['rows'][key]
    verify_export(p)
    stack.undo()
    assert writer.client.request('studio_snapshot') == original
    verify_export(p)
    stack.redo()
    assert writer.client.request('studio_snapshot') == after
    verify_export(p)
    path, _ = save_project_revision(capture_manual_save(page, p, 3), tmp_path/'proofread.2byteproj', compact=True)
    opened = load_project(path, apply_annotations=False)
    bind_studio_reader(opened)
    try:
        other = bind(opened)
        assert other.head == writer.head
        assert review(opened) == review(p)
        assert [row.text for row in read_cues(opened)] == [row.text for row in read_cues(p)]
        verify_export(opened)
    finally:
        release(opened)


def test_rejected_writer_cannot_publish_the_checked_row_or_its_text(workspace, monkeypatch):
    page, writer = workspace
    before = writer.client.request('studio_snapshot')
    held = deepcopy(review(page.project))

    def refuse(*args, **kwargs):
        raise RuntimeError('writer refused')

    monkeypatch.setattr(writer, 'commit', refuse)
    result = submit(page, {'c5': 'updated'})
    assert not result.changed and result.error == 'writer refused'
    assert review(page.project) == held
    assert read_cues(page.project)[5].text == 'Line 5'
    assert page.undo_stack.count() == 0
    assert writer.client.request('studio_snapshot') == before


def test_arbitrary_first_check_sees_the_other_rows_and_can_refuse(workspace):
    page, writer = workspace
    p = page.project
    original = writer.client.request('studio_snapshot')
    checked = []
    command = BatchReplaceTextCommand(p, {'c5': 'updated'}, glossary_ids=[],
                                      proofread_records={'c5': dict(base='updated', issues=[])})

    def check():
        checked.append(review(command.project)['c6']['issues'][0]['reason'])
        return False

    command.first_check = check
    page.undo_stack.push(command)
    assert checked == ['first'] and page.undo_stack.count() == 0
    assert writer.client.request('studio_snapshot') == original
    assert read_cues(p)[5].text == 'Line 5' and len(review(p)['c5']['issues']) == 2


def test_sequential_edits_keep_the_right_rank_and_every_review_and_word_record(workspace):
    page, writer = workspace
    p = page.project
    before = writer.client.request('studio_snapshot')
    for key in ('c78', 'c0', 'c21'):
        assert submit(page, {key: 'changed ' + key}).changed == {key}
    after = writer.client.request('studio_snapshot')
    for index, row in enumerate(after['cues']):
        key = row['id']
        if key in ('c78', 'c0', 'c21'):
            assert row['text'] == review(p)[key]['base'] == 'changed ' + key
        else:
            assert row == before['cues'][index]
    assert after['studio_state']['term_word_overrides']['c6'] == before['studio_state']['term_word_overrides']['c6']
    verify_export(p)
    for _ in range(3):
        page.undo_stack.undo()
    assert writer.client.request('studio_snapshot') == before
    verify_export(p)


def test_possible_handoff_keeps_the_entire_caption_context(workspace, monkeypatch):
    page, writer = workspace
    page.project._handoffs_seen = {('c4', 4000, 4500): {('c5', 4500)}}
    sizes = []
    mutate = BatchReplaceTextCommand._apply

    def apply(command, values):
        sizes.append(len(read_cues(command.project)))
        mutate(command, values)

    monkeypatch.setattr(BatchReplaceTextCommand, '_apply', apply)
    assert submit(page, {'c5': 'changed'}).changed == {'c5'}
    assert sizes == [80]
    verify_export(page.project)


def test_live_page_refreshes_one_row_and_coalesced_notifications_keep_both(workspace, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _review_copy

    host, writer = workspace
    p, stack = host.project, host.undo_stack
    host.project_path = str(tmp_path / 'review.2byteproj')
    # Observe what is handed to the page. Applying its decisions can publish
    # a separate autosave transaction that invalidates this hint afterwards.
    scopes = []
    stack.captionsIndexChanged.connect(lambda index: scopes.append(stack.review_row))
    view = GlossaryProofreadPage(SimpleNamespace(studio_page=host))
    view._project_path = host.project_path
    view._studio_project = p
    view._bind_stack(stack)
    view._build_rows(p, start_checks=False)
    view._apply_filter(committed_rows=review(p))
    assert published_root(p) is not None
    assert 'c6' in view._pickable_ids()
    copy = _review_copy(p, {'c6'})
    assert [cue.id for cue in copy.cues] == ['c6']
    copy.studio_state['term_word_overrides']['c6']['words'][0]['text'] = 'isolated'
    assert read_fields(p, 'studio_state')['term_word_overrides']['c6']['words'][0]['text'] == 'Line 6'
    assert published_root(p) is not None
    monkeypatch.setattr(view, '_schedule_local_checks', lambda *_: None)
    original = writer.client.request('studio_snapshot')
    try:
        view._edit_committed('c5', 'Edited')
        assert view._by_id['c5']['base'] == 'Edited'
        QApplication.processEvents()
        assert scopes == ['c5'] and stack.review_row is None
        view._undo()
        QApplication.processEvents()
        assert scopes[-1] == 'c5' and view._by_id['c5']['base'] == 'Line 5'
        assert writer.client.request('studio_snapshot') == original
        view._redo()
        QApplication.processEvents()
        assert view._by_id['c5']['base'] == 'Edited'
        assert submit(host, {'c7': 'changed 7'}).changed
        assert submit(host, {'c8': 'changed 8'}).changed
        QApplication.processEvents()
        assert scopes[-1] is None
        assert [view._by_id[key]['base'] for key in ('c7', 'c8')] == ['changed 7', 'changed 8']
        assert published_root(p) is not None
        verify_export(p)
    finally:
        view._rematch_timer.stop()
        view._bind_stack(None)
        view.shutdown()
        view.close()


def test_locked_cue_cannot_be_changed_via_scoped_submission(workspace):
    host, writer = workspace
    original = writer.client.request('studio_snapshot')
    host.project.studio_state['locked_cue_ids'] = ['c5']
    result = submit(host, {'c5': 'rejected'})
    assert result.states == {'c5': 'locked'} and not result.changed
    assert writer.client.request('studio_snapshot') == original and host.undo_stack.count() == 0


def test_intervening_transaction_invalidates_delayed_hint(workspace):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for

    page, _ = workspace
    p, stack = page.project, page.undo_stack
    scopes = []
    stack.captionsIndexChanged.connect(lambda index: scopes.append(stack.review_row))
    assert submit(page, {'c5': 'changed'}).changed == {'c5'}
    assert not scopes and stack._panel_review[1] == 'c5'
    with state_for(p).transaction(p, action_id='panel_note', dirty=DirtyDomain.AUTOSAVE,
                                  studio_state_keys={'panel'}, snapshot_cues=False):
        p.studio_state['panel'] = 'other'
    QApplication.processEvents()
    assert scopes == [None]


def test_metadata_only_command_and_undo_request_full_refresh(workspace):
    from PySide6.QtWidgets import QApplication

    page, _ = workspace
    p, stack = page.project, page.undo_stack
    scopes = []
    stack.captionsIndexChanged.connect(lambda index: scopes.append(stack.review_row))
    expected = entry_lookup(p, mode='original', cue_ids={'c5'})
    result = submit_text_changes(page, {'c5': 'Line 5'}, expected, label='标点', end_marks={'c5': False},
                                 proofread_records={'c5': dict(review(p)['c5'], dismissed=True)})
    assert result.changed == {'c5'}, result.error
    QApplication.processEvents()
    assert review(p)['c5']['dismissed']
    stack.undo()
    QApplication.processEvents()
    assert scopes == [None, None]
    assert not review(p)['c5'].get('dismissed') and read_cues(p)[5].text == 'Line 5'
