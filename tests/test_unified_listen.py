"""Exercise HistoryStack commits with a real isolated Rust process and sample store."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from tests import test_listen_contract as contract
from tests.test_listen_commands import tail_case, text_of
from twobyteasr.glossary import listen_learning, listen_outbox, listen_samples
from twobyteasr.projects import unified_document
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.timeline import listen_commands as commands
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


@pytest.fixture
def worker(monkeypatch, tmp_path):
    """Headless Rust session, with a private v3 sample store and no Qt application."""
    if not os.environ.get('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('requires a built Studio document engine')
    assert Path(os.environ['TWOBYTEASR_TEST_ROOT']).resolve() in tmp_path.resolve().parents
    listen_learning.shutdown()
    monkeypatch.setattr(listen_samples, 'path_for_samples', lambda: tmp_path / 'samples' / 'listen.sqlite3')
    monkeypatch.setattr(listen_learning, 'path_for_samples', listen_samples.path_for_samples)
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    project, _, item, _ = tail_case()
    session = unified_document.bind(project)
    try:
        yield project, session, item
    finally:
        unified_document.release(project)
        listen_learning.shutdown()


def _accept_keep(worker):
    from twobyteasr.projects.edit_journal import changes
    project, session, item = worker
    record = commands.make_record(project, item, 'keep_spoken', sound_checked=True)
    command = dict(commands.to_document_command(record), **record['rust_source'], origin='listen_check', marked=False)
    assert listen_outbox.prepare(command, item, commands.learning_context(project))
    before = session._send('studio_snapshot')['studio_state']
    after = dict(before, current_issue_decisions={item['id']: commands.saved_decision(record)})
    delta = []
    changes(before, after, ['studio_state'], delta)
    session.commit(session.head, 'checked', delta, command)
    snapshot = session._send('studio_snapshot')
    assert snapshot['studio_state'][commands.DECISIONS_KEY][item['id']]['heard'] is True
    return record['decision_id'], snapshot


@pytest.mark.parametrize('take_back', ['withdraw', 'delete', 'clear', 'rollback', 'disabled'])
def test_worker_personal_decision_has_priority_over_project_history(worker, take_back):
    _, session, _ = worker
    head = session.head
    key, snapshot = _accept_keep(worker)
    assert listen_outbox.reconcile(snapshot)[key]['learned']
    sample = listen_learning.samples()[0]['id']
    assert listen_learning.active_samples([key]) == {key: sample}
    if take_back == 'withdraw':
        assert listen_learning.undo_recent()
    elif take_back == 'delete':
        assert listen_learning.delete_sample(sample)
    elif take_back == 'clear':
        assert listen_learning.clear() == 1
    elif take_back == 'rollback':
        assert listen_learning.rollback(0)
    else:
        assert listen_learning.disable_sample(sample)
    for _ in range(2):
        session.checkout(head)
        assert not listen_learning.active_samples([key])
        session.checkout('checked')
        receipt = listen_outbox.reconcile(session._send('studio_snapshot'))[key]
        assert not receipt['pending']
        if take_back != 'disabled':
            assert not receipt['learned']
        assert not listen_learning.active_samples([key])
        assert not listen_learning.samples(usable=True)


@pytest.mark.parametrize('change', ['delete_after_lost_receipt', 'clear_before_retry', 'clear_without_store',
                                    'clear_unrelated', 'retry'])
def test_worker_retry_respects_sample_deletion(worker, monkeypatch, tmp_path, change):
    if change != 'clear_without_store':
        with listen_samples.Store():
            pass
    key, snapshot = _accept_keep(worker)
    original = listen_learning.record

    def failure(*a, **kw):
        if change == 'delete_after_lost_receipt':
            original(*a, **kw)
        raise OSError('missing receipt')

    with monkeypatch.context() as patch:
        patch.setattr(listen_learning, 'record', failure)
        assert listen_outbox.reconcile(snapshot)[key]['pending']
    if change == 'delete_after_lost_receipt':
        assert listen_learning.delete_sample(listen_learning.samples()[0]['id'])
    elif change == 'clear_before_retry':
        listen_learning.clear()
    elif change == 'clear_without_store':
        assert not listen_samples.path_for_samples().exists()
        assert listen_learning.clear() == 0
        assert not listen_samples.path_for_samples().exists()
        with listen_outbox._queue() as queue:
            assert queue.execute('SELECT payload FROM delivery WHERE id=?', (key,)).fetchone()[0] is None
    elif change == 'clear_unrelated':
        assert listen_learning.clear(path=tmp_path / 'other' / 'samples.sqlite3') == 0
    should_learn = change in ('retry', 'clear_unrelated')
    for _ in range(2):
        result = listen_outbox.reconcile(snapshot)[key]
        assert not result['pending'] and result['learned'] == should_learn
        assert len(listen_learning.samples(usable=True)) == int(should_learn)
    with listen_outbox._queue() as queue:
        assert queue.execute('SELECT payload FROM delivery WHERE id=?', (key,)).fetchone()[0] is None


@pytest.mark.parametrize('field,value', [('heard', True), ('reloaded', {'tool': 'another source'}),
                                         ('edit_intent', 'UNLISTED'),
                                         ('text_after', 'different'), ('text_before', 'different')])
def test_native_ledger_cannot_rewrite_listening_evidence(worker, field, value):
    from twobyteasr.projects.edit_journal import changes
    project, session, item = worker
    record = commands.make_record(project, item, 'keep_spoken', sound_checked=False)
    command = dict(commands.to_document_command(record), **record['rust_source'], origin='listen_check', marked=False)
    before = session._send('studio_snapshot')
    state = before['studio_state']
    forged = commands.saved_decision(record)
    forged[field] = value
    if field == 'edit_intent':
        command[field] = value
    delta = []
    changes(state, dict(state, current_issue_decisions={item['id']: forged}), ['studio_state'], delta)
    with pytest.raises(RuntimeError, match='listen .*mismatch|unknown listen intent'):
        session.commit(session.head, 'forged', delta, command)
    assert session._send('studio_snapshot') == before
    assert not listen_outbox.has_entries(session.delivery_scope)


def test_worker_refuses_external_macro_before_queuing(worker):
    project, session, item = worker
    record = commands.make_record(project, item, 'keep_spoken', sound_checked=True)
    page = SimpleNamespace(project=project, undo_stack=SimpleNamespace(macro_depth=1))
    answer = commands.apply(page, record, item=item)
    assert not answer.ok and answer.code == 'unsupported_macro'
    assert not listen_outbox.has_entries(session.delivery_scope)
    assert not listen_samples.path_for_samples().exists()


def test_worker_rollback_to_a_project_undo_is_not_a_new_redo(worker):
    _, session, _ = worker
    head = session.head
    key, snapshot = _accept_keep(worker)
    assert listen_outbox.reconcile(snapshot)[key]['learned']
    session.checkout(head)
    with listen_samples.Store(create=False) as store:
        undone = store.version()
    session.checkout('checked')
    assert listen_learning.samples(usable=True)
    assert listen_learning.rollback(undone)
    assert not listen_learning.samples(usable=True)
    session.reconcile()
    assert not listen_learning.samples(usable=True)


@pytest.fixture
def native_page(monkeypatch, tmp_path):
    if not os.environ.get('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('requires a built Studio document engine')
    assert Path(os.environ['TWOBYTEASR_TEST_ROOT']).resolve() in tmp_path.resolve().parents
    app = QApplication.instance() or QApplication([])
    listen_learning.shutdown()
    monkeypatch.setattr(listen_samples, 'path_for_samples', lambda: tmp_path/'samples'/'listen.sqlite3')
    monkeypatch.setattr(listen_learning, 'path_for_samples', listen_samples.path_for_samples)
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    page = QWidget()
    page.project = None

    def set_text(key, text, *, command_text, origin):
        page.undo_stack.push(SetCueFieldsCommand(page.project, key, {'text': text}, command_text, origin=origin))
        return True

    page.cue_controller = SimpleNamespace(set_text=set_text)
    try:
        yield page
    finally:
        if page.project is not None:
            unified_document.release(page.project)
        listen_learning.shutdown()
        page.close()
        app.processEvents()


def bind_page(page, project):
    page.project = project
    page.undo_stack = HistoryStack(page)
    return unified_document.bind(project)


@pytest.fixture
def desk(native_page):
    project, _, first, last = tail_case()
    return native_page, bind_page(native_page, project), first, last


@pytest.mark.parametrize('case', json.loads(contract.GOLDEN.read_text(encoding='utf8'))['cases'],
                         ids=lambda case: case['name'])
def test_listen_contract_in_native_studio(native_page, case):
    build = next(fn for name, _, fn in contract.CASES if name == case['name'])
    project, item, _, _, change = build()
    if change:
        change(project)
    session = bind_page(native_page, project)
    # The fixed commands omit the live revision and identity. In Studio the
    # item builder and command dispatcher supply these from the open project.
    item['media']['identity'] = project.generation_metadata['media_identity']
    record = dict(case['command'], rust_source=commands._rust_source(project, session))
    record['expected_revision'] = dict(record['expected_revision'], project_revision=commands.project_revision(project))
    assert contract.snapshot(project) == case['before']
    before = session._send('studio_snapshot')
    result = commands.apply(native_page, record, item=item, learning=None)
    assert result.code == case['result']['code'], result.message
    assert result.ok == case['result']['ok']
    assert result.boundary_moved == case['result']['boundary_moved']
    if not result.ok:
        assert session._send('studio_snapshot') == before
        assert native_page.undo_stack.count() == 0
        return
    assert native_page.undo_stack.count() == 1
    assert contract.snapshot(project) == case['after']
    after = session._send('studio_snapshot')
    assert after['studio_state'][commands.DECISIONS_KEY] == case['saved_decision']
    assert (after['studio_state'].get('manual_caption_text') or {}) == case['human_text']
    native_page.undo_stack.undo()
    assert contract.snapshot(project) == case['before'] and not contract.decisions(project)
    native_page.undo_stack.redo()
    assert contract.snapshot(project) == case['after']
    assert session._send('studio_snapshot')['studio_state'][commands.DECISIONS_KEY] == case['saved_decision']


@pytest.mark.parametrize('locked', ['c0', 'c1'])
def test_listen_move_with_one_locked_side_is_atomic(native_page, locked):
    project, item, choice, _, _ = contract.move_next()
    project.studio_state['locked_cue_ids'] = [locked]
    session = bind_page(native_page, project)
    before = session._send('studio_snapshot')
    record = commands.make_record(project, item, choice, sound_checked=True)
    assert commands.apply(native_page, record, item=item).code == 'locked'
    assert session._send('studio_snapshot') == before and native_page.undo_stack.count() == 0
    assert not listen_learning.samples()


def decide(desk, choice, **options):
    page, session, item, _ = desk
    record = commands.make_record(page.project, item, choice, sound_checked=True, **options)
    result = commands.apply(page, record, item=item)
    assert result.ok, result.message
    assert not hasattr(page.undo_stack, '_rust_listen')
    assert session._send('studio_snapshot')['studio_state'][commands.DECISIONS_KEY][item['id']]['decision_id'] == record['decision_id']
    return result


@pytest.mark.parametrize('choice', ['confirm_extra', 'keep_spoken', 'correct', 'move_next',
                                    'skip', 'unsure', 'editing_choice'])
def test_transaction_and_checkout(desk, choice):
    page, session, first, _ = desk
    old = text_of(page.project, 'c0')
    options = {'typed': '保密协定。', 'edit_intent': 'ASR_SUBSTITUTION'} if choice == 'correct' else {}
    if choice == 'editing_choice':
        options = {'typed': '保密协议。'}
    result = decide(desk, choice, **options)
    expected = int(choice not in ('skip', 'unsure', 'editing_choice'))
    assert result.learned['learned'] == expected, result.learned
    assert sum(row["valid"] for row in listen_learning.samples()) == expected
    assert not commands.apply(page, result.record, item=first)
    assert page.undo_stack.count() == 1
    for _ in range(2):
        page.undo_stack.undo()
        assert text_of(page.project, 'c0') == old
        assert not any(row["valid"] for row in listen_learning.samples())
        page.undo_stack.redo()
        assert sum(row["valid"] for row in listen_learning.samples()) == expected
    if expected:
        with listen_samples.Store(create=False) as store:
            assert store.db.execute('SELECT count(*) FROM decisions').fetchone()[0] == 1


def test_explicit_listen_then_apply_does_not_turn_the_result_into_training(desk):
    page, session, item, _ = desk
    original = text_of(page.project, 'c0')
    record = commands.make_record(page.project, item, 'correct', typed='保密协定。',
                                  edit_intent='ASR_SUBSTITUTION', sound_checked=True)
    result = commands.apply(page, record, item=item, learning=None)
    assert result.ok and not result.learned['learned'] and text_of(page.project, 'c0') == '保密协定。'
    page.undo_stack.undo()
    assert text_of(page.project, 'c0') == original
    page.undo_stack.redo()
    session.reconcile()
    assert text_of(page.project, 'c0') == '保密协定。' and not listen_learning.samples()


def test_busy_after_commit_then_retry(desk, monkeypatch):
    page, session, first, _ = desk
    with monkeypatch.context() as patch:
        patch.setattr(listen_learning, 'record', lambda *a, **k: dict(learned=False, reason='busy'))
        result = decide(desk, 'confirm_extra')
        assert result.learned['pending'] and result.message
        assert not any(row["valid"] for row in listen_learning.samples())
    page.undo_stack.undo()
    assert not any(row["valid"] for row in listen_learning.samples())
    page.undo_stack.redo()
    session.reconcile()
    assert sum(row["valid"] for row in listen_learning.samples()) == 1


def test_same_project_id_different_files_have_independent_listen_histories(desk, tmp_path):
    from shutil import copyfile
    from twobyteasr.projects.studio_project import load_project, save_project

    page, _, first, last = desk
    unified_document.release(page.project)
    path_a = save_project(page.project, tmp_path / 'a.2byteproj')
    path_b = copyfile(path_a, tmp_path / 'b.2byteproj')
    page.project._rust_delivery_path = os.path.normcase(os.path.realpath(path_a))
    a = unified_document.bind(page.project)
    result_a = decide((page, a, first, last), 'keep_spoken')
    assert result_a.record['rust_source']['delivery_scope'] == a.delivery_scope
    assert listen_outbox.has_entries(a.delivery_scope)
    assert not listen_outbox.has_entries(page.project.project_id)

    other = QWidget()
    other.project = load_project(path_b)
    other.project._rust_delivery_path = os.path.normcase(os.path.realpath(path_b))
    other.undo_stack = HistoryStack(other)
    other.cue_controller = SimpleNamespace()
    try:
        b = unified_document.bind(other.project)
        assert a.project_id == b.project_id and a.delivery_scope != b.delivery_scope
        assert not listen_outbox.has_entries(b.delivery_scope)
        assert sum(row['valid'] for row in listen_learning.samples()) == 1
        result_b = decide((other, b, last, first), 'keep_spoken')

        def states():
            with listen_samples.Store(create=False) as store:
                return tuple(store.decision(r.record['decision_id'])['state'] for r in (result_a, result_b))

        assert states() == ('active', 'active')
        page.undo_stack.undo()
        b.reconcile()
        assert states() == ('revoked', 'active')
        page.undo_stack.redo()
        other.undo_stack.undo()
        a.reconcile()
        assert states() == ('active', 'revoked')
        other.undo_stack.redo()
        assert states() == ('active', 'active')
    finally:
        unified_document.release(other.project)
        other.close()


def test_stale_source_and_lock(desk):
    page, session, first, _ = desk
    p = page.project
    record = commands.make_record(p, first, 'confirm_extra', sound_checked=True)
    p.studio_state['locked_speakers'] = ['S00']
    assert commands.apply(page, record, item=first).code == 'locked'
    p.studio_state.pop('locked_speakers')
    p.media.path = 'changed.mp4'
    assert commands.apply(page, record, item=first).code == 'stale'
    p.media.path = ''
    record['rust_source']['rust_revision'] += 1
    assert commands.apply(page, record, item=first).code == 'stale'
    assert not listen_outbox.has_entries(p.project_id)
    assert not any(row["valid"] for row in listen_learning.samples())



def test_rejected_macro_never_teaches(desk):
    page, session, first, _ = desk
    record = commands.make_record(page.project, first, 'confirm_extra', sound_checked=True)
    record['source_time'] = first['source_range'] = [-2.0, 0.0]
    answer = commands.apply(page, record, item=first)
    assert not answer.ok and 'clock' in answer.message
    assert not hasattr(page.undo_stack, '_rust_listen')
    assert session.client.revision == 0
    assert not listen_learning.samples()
    assert not listen_outbox.has_entries(page.project.project_id)


def test_repeated_unheard_confirmation_keeps_earlier(desk):
    page, session, first, _ = desk
    decide(desk, 'keep_spoken')
    again = commands.make_record(page.project, first, 'keep_spoken', sound_checked=False)
    result = commands.apply(page, again, item=first)
    assert result.learned['reason'] == 'kept_earlier', result.message
    key = again['decision_id']
    assert listen_learning.active_samples([key])[key] == listen_learning.samples()[0]['id']
    assert sum(r['valid'] for r in listen_learning.samples()) == 1
    page.undo_stack.undo()
    assert sum(r['valid'] for r in listen_learning.samples()) == 1
    page.undo_stack.undo()
    assert not any(r['valid'] for r in listen_learning.samples())


def test_commit_before_receipt_reopens_once(desk, monkeypatch):
    page, session, first, _ = desk
    original = listen_learning.record

    def interrupt(*args, **kwargs):
        original(*args, **kwargs)
        raise OSError('lost receipt')

    with monkeypatch.context() as patch:
        patch.setattr(listen_learning, 'record', interrupt)
        result = decide(desk, 'confirm_extra')
        assert result.learned['pending']
    unified_document.release(page.project)
    session = unified_document.bind(page.project)
    session.reconcile()
    with listen_samples.Store(create=False) as store:
        assert store.db.execute('SELECT count(*) FROM decisions').fetchone()[0] == 1
    assert sum(r['valid'] for r in listen_learning.samples()) == 1


def test_marked_correction_uses_same_transaction(desk):
    page, session, first, _ = desk
    result = commands.mark_recognition_fix(page, 'c0', '保密协定，我。', edit_intent='ASR_SUBSTITUTION')
    assert result.ok, result.message
    assert session.client.revision == 1 and not result.learned['learned']
    page.undo_stack.undo()
    assert not listen_learning.samples()


@pytest.mark.parametrize('choice', ['confirm_extra', 'correct', 'move_next', 'skip'])
@pytest.mark.parametrize('broken', ['refused', 'not shown'])
def test_the_project_waits_for_the_writer(desk, monkeypatch, choice, broken):
    """A decision reaches the captions once it is accepted. One that is not can be made again."""
    page, session, item, _ = desk
    options = {'typed': '保密协定。', 'edit_intent': 'ASR_SUBSTITUTION'} if choice == 'correct' else {}
    before, writer, head = contract.snapshot(page.project), session._send('studio_snapshot'), session.head
    seen = []

    def commit(self, *args, **more):
        seen.append(contract.snapshot(page.project))
        if broken == 'refused':
            raise RuntimeError('refused')
        return accept(self, *args, **more)
    accept = type(session).commit
    with monkeypatch.context() as patch:
        patch.setattr(type(session), 'commit', commit)
        if broken == 'not shown':
            from twobyteasr.studio import field_projection

            def fail(*_args):
                raise RuntimeError('not shown')
            patch.setattr(field_projection, 'project_records', fail)
        record = commands.make_record(page.project, item, choice, sound_checked=True, **options)
        assert commands.apply(page, record, item=item).code == 'failed'
    assert seen == [before] and contract.snapshot(page.project) == before
    assert session._send('studio_snapshot') == writer and session.head == head
    assert page.undo_stack.count() == 0 and not listen_learning.samples()
    if broken == 'refused':
        result = commands.apply(page, record, item=item)    # the same decision, sent again
        assert result.ok, result.message
    else:
        decide(desk, choice, **options)                     # the writer has counted on: heard again
    page.undo_stack.undo()
    assert contract.snapshot(page.project) == before
