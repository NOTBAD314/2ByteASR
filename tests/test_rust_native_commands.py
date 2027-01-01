"""Match the live HistoryStack, Rust writer and durable Studio checkpoints.

Run with scripts/unified_sandbox.py -m pytest and TWOBYTE_DOCUMENT_EXE pointing
to the worker built from this checkout. No models or personal data are used.
"""
import json
import threading
from pathlib import Path

import orjson
import pytest

from tests.test_unified_background import studio, drain
from twobyteasr.glossary.proofread_decisions import (
    IgnoreProofreadGroupCommand, IgnoreProofreadRowCommand, IgnoreProofreadRowsCommand,
)
from twobyteasr.glossary.proofread_retention import REVIEW_KEY
from twobyteasr.glossary.proofread_rules import DECISIONS_KEY
from twobyteasr.projects import rust_native_commands as native, unified_document, unified_storage as storage
from twobyteasr.projects.save_ownership import access, bind_studio_reader
from twobyteasr.projects.studio_project import load_project, project_backup_path
from twobyteasr.storage.studio_checkpoint import MAGIC, _scan, decode
from twobyteasr.studio.caption_editor import IssueDecisionsCommand
from twobyteasr.studio.subtitle_visibility import VisibilityCommand
from twobyteasr.subtitle_rules import subtitle_translation as tr
from twobyteasr.timeline.studio_commands import (
    SetCueTranslationCommand, SetCuesAppearanceCommand, SetCuesFieldsCommand,
)


def snapshot(core):
    return core.client.request('studio_snapshot')


def save(page):
    page.save()
    drain(page)
    assert not page.errors
    return Path(page.session.project_path)


def make(which, page, project):
    return {
        'translation': lambda: SetCueTranslationCommand(project, 'c2', '改译文'),
        'appearance': lambda: SetCuesAppearanceCommand(project, {'c2': {'size': 39}, 'c3': {'size': 48}}),
        'style': lambda: SetCuesFieldsCommand(project, ['c2', 'c3'], {'effect_id': 'fade'}),
        'visibility': lambda: VisibilityCommand(page, 'S00', False),
        'issues': lambda: IssueDecisionsCommand(project, {'c2': {'note': 'keep'}}),
        'row': lambda: IgnoreProofreadRowCommand(project, 'c2', {'ignore': ['id']}),
        'group': lambda: IgnoreProofreadGroupCommand(project, 'c2', {'ignore': ['id']}),
        'rows': lambda: IgnoreProofreadRowsCommand(project, {'c2': ['a'], 'c3': ['b']}),
    }[which]()


def check(which, root):
    state = root['studio_state']
    if which == 'translation':
        assert root['generation_metadata']['translations']['c2'] == '改译文'
        assert root['generation_metadata']['translation_records']['records']['c2']['origin'] == 'manual'
    elif which == 'appearance':
        assert [c['appearance_override']['size'] for c in root['cues'][2:4]] == [39, 48]
    elif which == 'style':
        assert all(c['effect_id'] == 'fade' for c in root['cues'][2:4])
    elif which == 'visibility':
        assert state['subtitle_track_visibility']['S00'] is False
    elif which == 'issues':
        assert state['current_issue_decisions']['c2'] == {'note': 'keep'}
    else:
        assert state[DECISIONS_KEY]['c2'] == (['a'] if which == 'rows' else {'ignore': ['id']})
        if which != 'group':
            assert state[REVIEW_KEY]['rows']['c2']['dismissed'] is True


@pytest.mark.parametrize('which', ['translation', 'appearance', 'style', 'visibility',
                                   'issues', 'row', 'group', 'rows'])
def test_one_intent_one_commit_with_reversible_receipt(studio, which, monkeypatch):
    page, project, core = studio
    shown = []
    page._show_subtitle_visibility = lambda *args: shown.append(args)
    prior = snapshot(core)
    head, rank = core.head, page.undo_stack.index()
    with access(project):
        cmd = make(which, page, project)
    writes = []
    send = core.client.request

    def observe(op, **data):
        if op == 'studio_edit':
            writes.append(data)
        assert op not in ('studio_snapshot', 'studio_projection')
        return send(op, **data)

    with monkeypatch.context() as scoped:
        scoped.setattr(core.client, 'request', observe)
        scoped.setattr('twobyteasr.studio.rehearsal.rehearse', lambda *_: pytest.fail('full rehearsal'))
        scoped.setattr(type(cmd), 'redo', lambda *_: pytest.fail('provisional GUI mutation'))
        page.undo_stack.push(cmd)
    assert len(writes) == 1 and 'field_intent' in writes[0] and 'delta' not in writes[0]
    assert len(orjson.dumps(writes)) < 4096
    accepted = snapshot(core)
    check(which, accepted)
    assert core.head != head and page.undo_stack.index() == rank + 1
    tip = core.head
    page.undo_stack.undo()
    assert core.head == head and snapshot(core) == prior
    page.undo_stack.redo()
    assert core.head == tip and snapshot(core) == accepted
    if which == 'visibility':
        assert shown == [('S00', False), ('S00', True), ('S00', False)]
    path = save(page)
    check(which, decode(path.read_bytes()))
    reopened = load_project(path)
    bind_studio_reader(reopened)
    other = unified_document.bind(reopened)
    try:
        assert other.head == tip and not other.unmatched
        check(which, snapshot(other))
        other.checkout(head)
        rolled = snapshot(other)
        assert rolled['cues'] == prior['cues']
        for field, keys in [('generation_metadata', ('translations', 'translation_records')),
                            ('studio_state', ('current_issue_decisions', 'subtitle_track_visibility', DECISIONS_KEY))]:
            for key in keys:
                assert rolled[field].get(key) == prior[field].get(key)
        other.checkout(tip)
        check(which, snapshot(other))
    finally:
        unified_document.release(reopened)


def test_clear_and_reopen_keep_manual_intent(studio, monkeypatch):
    page, project, core = studio
    monkeypatch.setenv('TWOBYTEASR_NATIVE_BINARY_ONLY', '1')
    tips = []
    for text in ('人工译文', ''):
        with access(project):
            cmd = SetCueTranslationCommand(project, 'c1', text)
        page.undo_stack.push(cmd)
        tips.append(core.head)
    assert tr.translation_revisions(project)['c1'] >= 2
    target = save(page)
    before = target.read_bytes()
    data = decode(before)
    record = data['generation_metadata']['translation_records']['records']['c1']
    assert record['cleared'] and record['text'] == '' and record['origin'] == 'manual'
    assert record['previous'][0]['text'] == '人工译文'
    assert 'c1' not in data['generation_metadata'].get('translations', {})
    dest = native.export_compatible_json(target, target.with_name('legacy.2byteproj'))
    assert json.loads(dest.read_bytes())['generation_metadata']['translation_records']['records']['c1'] == record
    assert target.read_bytes() == before
    with pytest.raises(FileExistsError):
        native.export_compatible_json(target, dest)
    assert target.read_bytes() == before
    reopened = load_project(target)
    bind_studio_reader(reopened)
    other = unified_document.bind(reopened)
    try:
        assert other.head == tips[1] and not other.unmatched
        other.checkout(tips[0])
        assert snapshot(other)['generation_metadata']['translations']['c1'] == '人工译文'
        other.checkout(tips[1])
        meta = snapshot(other)['generation_metadata']
        assert 'c1' not in meta.get('translations', {})
        restored = meta['translation_records']['records']['c1']
        for field in ('text', 'origin', 'cleared', 'previous', 'source_sha', 'manual_punctuation_epoch'):
            assert restored[field] == record[field]
    finally:
        unified_document.release(reopened)


def test_refused_and_failed_projection_are_atomic(studio, monkeypatch):
    page, project, core = studio
    before, head = snapshot(core), core.head
    with access(project):
        cmd = make('style', page, project)
        prepared, _ = native.prepare(project, cmd)
    prepared.body['rows'][-1]['id'] = 'wrong-id'
    with pytest.raises(RuntimeError, match='stale caption rank'):
        core.client.request('studio_edit', parent=head, target='bad', field_intent=prepared.body, publish_token='b'*32)
    assert snapshot(core) == before
    def fail(*args):
        raise ValueError('projection interrupted')
    monkeypatch.setattr('twobyteasr.studio.field_projection.project_records', fail)
    with pytest.raises(ValueError, match='projection interrupted'):
        page.undo_stack.push(cmd)
    assert core.head == head and snapshot(core) == before and not core.broken
    assert page.undo_stack.graph['head'] == head
    assert 'bad' not in page.undo_stack.graph['nodes']


def test_exact_types_old_workers_and_preview_fall_back(studio, monkeypatch):
    page, project, core = studio
    class Extra(IssueDecisionsCommand):
        pass
    with access(project):
        assert native.prepare(project, Extra(project, {'id': {'a': 1}})) is None
        assert native.prepare(project, SetCuesFieldsCommand(project, ['c1'], {'text': 'needs remapping'})) is None
        cmd = make('issues', page, project)
        assert native.prepare(project, cmd) is not None
        monkeypatch.setattr(core, 'field_intents', False)
        assert native.prepare(project, cmd) is None
        monkeypatch.setattr(core, 'field_intents', True)
        monkeypatch.setattr(project, '_caption_preview_active', True, raising=False)
        assert native.prepare(project, cmd) is None


@pytest.mark.parametrize('studio', [(320, 3)], indirect=True)
def test_binary_only_pins_sparse_blocks_and_rejects_missing_parent(studio, monkeypatch):
    page, project, core = studio
    monkeypatch.delenv('TWOBYTEASR_NATIVE_BINARY_ONLY', raising=False)
    assert not native.binary_only()
    monkeypatch.setenv('TWOBYTEASR_NATIVE_BINARY_ONLY', 'true')
    assert not native.binary_only()
    monkeypatch.setenv('TWOBYTEASR_NATIVE_BINARY_ONLY', '1')
    tickets = []
    read = storage.read_ticket
    def inspect(raw, **kw):
        tickets.append((raw, kw.get('known')))
        return read(raw, **kw)
    monkeypatch.setattr(storage, 'read_ticket', inspect)
    monkeypatch.setattr('twobyteasr.projects.persistence_queue.save_project_revision',
                        lambda *a, **k: pytest.fail('legacy save'))
    target = save(page)
    original = target.read_bytes()
    assert original.startswith(MAGIC)
    with access(project):
        cmd = make('appearance', page, project)
    page.undo_stack.push(cmd)
    save(page)
    saved = target.read_bytes()
    assert saved.startswith(original) and len(saved) > len(original)
    assert project_backup_path(target).read_bytes() == original
    check('appearance', decode(saved))
    raw, known = tickets[-1]
    assert raw.startswith(b'2BYTET03')
    _, _, _, blocks = orjson.loads(raw[16 + int.from_bytes(raw[8:16], 'little'):])
    assert sum(size == 0 for size, *_ in blocks) == len(blocks) - 1 >= 1
    assert all(digest in known for size, _, digest, _ in blocks if not size)
    with pytest.raises(ValueError):
        read(raw, known={})
    assert _scan(saved)[3] == len(saved)
    assert not any(path.suffix == '.json' for path in target.parent.iterdir() if path.is_file())


def test_delayed_binary_save_survives_newer_edits(studio, monkeypatch):
    page, project, core = studio
    monkeypatch.setenv('TWOBYTEASR_NATIVE_BINARY_ONLY', '1')
    target = save(page)
    old = target.read_bytes()
    with access(project):
        page.undo_stack.push(make('style', page, project))
    entered, release = threading.Event(), threading.Event()
    append = storage._append
    def stalled(path, *args, **kwargs):
        if Path(path) == target:
            entered.set()
            assert release.wait(5)
        return append(path, *args, **kwargs)
    monkeypatch.setattr(storage, '_append', stalled)
    try:
        page.save()
        assert entered.wait(4)
        with access(project):
            page.undo_stack.push(make('appearance', page, project))
        assert target.read_bytes() == old
    finally:
        release.set()
        drain(page)
    assert not page.errors
    assert not page.undo_stack.isClean()
    check('style', decode(target.read_bytes()))
    assert 'size' not in decode(target.read_bytes())['cues'][2]['appearance_override']
    check('appearance', snapshot(core))
    check('appearance', decode(save(page).read_bytes()))
    assert page.undo_stack.isClean()


@pytest.mark.parametrize('enabled', [False, True])
def test_detailed_verification_keeps_compatibility_by_default_and_fences_binary(studio, monkeypatch, enabled):
    page, project, core = studio
    monkeypatch.setenv('TWOBYTE_STUDIO_VERIFY_PROJECTION', '1')
    monkeypatch.setenv('TWOBYTEASR_NATIVE_BINARY_ONLY', '1' if enabled else '0')
    frozen = []
    original = core.freeze

    def record(**kwargs):
        frozen.append(kwargs.get('storage', False))
        return original(**kwargs)

    monkeypatch.setattr(core, 'freeze', record)
    path = save(page)
    assert frozen == [enabled]
    assert path.read_bytes().startswith(MAGIC)
    assert decode(path.read_bytes())['cues'] == snapshot(core)['cues']
    assert bool(getattr(core, '_ticket_blocks', {})) is enabled


def test_queued_formal_write_cannot_downgrade_to_json(studio, monkeypatch):
    from twobyteasr.projects import unified_background as bg
    from twobyteasr.projects.studio_save import _capture_projection
    page, project, core = studio
    monkeypatch.setenv('TWOBYTEASR_NATIVE_BINARY_ONLY', '1')
    target = save(page)
    previous = target.read_bytes()
    with access(project):
        page.undo_stack.push(make('style', page, project))
    # A lost or misrouted ticket on a formal save must not reach a legacy writer.
    monkeypatch.setattr(bg, 'capture_background', lambda p, obj, generation, **kw: _capture_projection(p, obj, generation))
    page.save()
    drain(page)
    assert page.errors and 'Rust' in page.errors[-1]
    assert target.read_bytes() == previous and not page.undo_stack.isClean()


def test_older_pinned_ticket_can_be_read_after_a_newer_save(studio, monkeypatch):
    page, project, core = studio
    monkeypatch.setenv('TWOBYTEASR_NATIVE_BINARY_ONLY', '1')
    save(page)
    with access(project):
        page.undo_stack.push(make('style', page, project))
    first = core.freeze(storage=True)
    old = snapshot(core)
    with access(project):
        page.undo_stack.push(make('appearance', page, project))
    second = core.freeze(storage=True)
    assert list(second.read()['cues']) == snapshot(core)['cues']
    assert list(first.read()['cues']) == old['cues']
    assert decode(save(page).read_bytes())['cues'] == snapshot(core)['cues']


@pytest.mark.parametrize('same_row', [True, False])
def test_dismiss_after_background_delivery_never_removes_paid_suggestions(studio, same_row):
    from twobyteasr.glossary.proofread_retention import put_records
    from twobyteasr.projects.studio_runtime_state import state_for, DirtyDomain
    page, project, core = studio

    def arrive(key):
        delivered = {key: {'issues': [{'source': 'recorded', 'id': key}], 'retained': True}}
        with state_for(project).transaction(project, action_id='proofread_review_rows',
                dirty=DirtyDomain.AUTOSAVE, affected_cue_ids=delivered, snapshot_cues=False):
            put_records(project, delivered)

    arrive('c3')
    if same_row:
        arrive('c2')
    with access(project):
        page.undo_stack.push(make('row', page, project))
    arrive('c4')
    for travel in (None, page.undo_stack.undo, page.undo_stack.redo):
        if travel:
            travel()
        records = project.studio_state[REVIEW_KEY]['rows']
        assert records['c3']['issues'][0]['id'] == 'c3'
        assert records['c4']['issues'][0]['id'] == 'c4'
        if same_row:
            assert records['c2']['issues'][0]['id'] == 'c2'
        assert bool(records.get('c2', {}).get('dismissed')) is (travel != page.undo_stack.undo)
    saved = decode(save(page).read_bytes())
    assert saved['studio_state'][REVIEW_KEY]['rows'] == records


def test_a_later_paid_row_survives_undoing_the_first_ignore(studio):
    from twobyteasr.glossary.proofread_retention import put_records
    from twobyteasr.projects.studio_runtime_state import state_for, DirtyDomain
    page, project, core = studio
    with access(project):
        page.undo_stack.push(make('row', page, project))
    delivery = {'c3': {'issues': ['paid'], 'retained': True}}
    with state_for(project).transaction(project, action_id='proofread_review_rows',
            dirty=DirtyDomain.AUTOSAVE, affected_cue_ids=delivery, snapshot_cues=False):
        put_records(project, delivery)
    page.undo_stack.undo()
    assert project.studio_state[REVIEW_KEY]['rows'] == delivery
    page.undo_stack.redo()
    assert project.studio_state[REVIEW_KEY]['rows']['c3'] == delivery['c3']
    assert project.studio_state[REVIEW_KEY]['rows']['c2']['dismissed']


def test_issue_updates_show_then_notify_with_subscribers(studio):
    from twobyteasr.projects.studio_runtime_state import state_for
    page, project, core = studio
    calls = []
    state_for(project).subscribe(lambda *_: None)
    cmd = IssueDecisionsCommand(project, {'c1': {'decision': 'ok'}}, lambda: calls.append('changed'))
    cmd.on_screen = lambda: lambda undone: calls.append('undo' if undone else 'show')
    page.undo_stack.push(cmd)
    page.undo_stack.undo()
    page.undo_stack.redo()
    assert calls == ['show', 'changed', 'undo', 'changed', 'show', 'changed']


def test_visual_normalization_does_not_diverge_at_save(studio):
    page, project, core = studio
    with access(project):
        cmd = SetCuesFieldsCommand(project, ['c2'], {'style_id': '', 'effect_id': ' fade '})
    page.undo_stack.push(cmd)
    row = decode(save(page).read_bytes())['cues'][2]
    assert (row['style_id'], row['effect_id']) == ('default', 'fade')
    page.undo_stack.undo()
    assert snapshot(core)['cues'][2]['effect_id'] == 'none'


def test_visual_command_construction_keeps_the_published_caption_tree(studio):
    from twobyteasr.projects.document_read import published_root
    page, project, core = studio
    page._show_subtitle_visibility = lambda *_: None
    for kind in ('appearance', 'style', 'visibility'):
        root = published_root(project)
        assert root is not None
        cmd = make(kind, page, project)
        assert published_root(project) is root
        page.undo_stack.push(cmd)
        assert published_root(project) is not None
        check(kind, snapshot(core))
        page.undo_stack.undo()
        assert published_root(project) is not None
        page.undo_stack.redo()
        assert published_root(project) is not None
    saved = decode(save(page).read_bytes())
    check('style', saved)
    check('visibility', saved)


def test_binary_request_is_pinned_at_creation(monkeypatch):
    from dataclasses import replace
    from twobyteasr.projects.persistence_queue import SaveRequest
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    monkeypatch.setenv('TWOBYTEASR_NATIVE_BINARY_ONLY', '1')
    request = SaveRequest('formal', object(), 'test.2byteproj', None)
    monkeypatch.delenv('TWOBYTEASR_NATIVE_BINARY_ONLY')
    assert replace(request, revision=object()).binary_only is True
    assert not SaveRequest('formal', object(), request.path, None).binary_only


def test_derived_appearance_key_uses_the_original_resolution_path(studio):
    page, project, core = studio
    with access(project):
        cmd = SetCuesAppearanceCommand(project, {'c2#seg': {'size': 48}})
        assert native.prepare(project, cmd) is None
    page.undo_stack.push(cmd)
    assert snapshot(core)['cues'][2]['appearance_override'] == {'size': 48}
    page.undo_stack.undo()
    assert snapshot(core)['cues'][2]['appearance_override'] == {}
    assert not core.broken


def test_borrowing_metadata_alone_does_not_falsely_reject_an_appearance(studio):
    from twobyteasr.projects.document_read import root_of
    page, project, core = studio
    project._formal_owner.retire()
    assert root_of(project) is not None
    with access(project):
        command = make('appearance', page, project)
        assert native.prepare(project, command) is None
    page.undo_stack.push(command)
    check('appearance', snapshot(core))
    page.undo_stack.undo()
    assert snapshot(core)['cues'][2]['appearance_override'] == {}
    assert not core.broken


def test_every_truncation_and_one_bit_in_every_byte_of_an_actual_two_save_file(studio, monkeypatch):
    """No synthetic directory or fabricated backup in this exhaustive boundary check."""
    from twobyteasr.storage.studio_checkpoint import NewerProject, complete_part

    page, project, core = studio
    monkeypatch.setenv('TWOBYTEASR_NATIVE_BINARY_ONLY', '1')
    target = save(page)
    first = target.read_bytes()
    with access(project):
        page.undo_stack.push(make('translation', page, project))
    changed = save(page).read_bytes()
    backup = project_backup_path(target)
    assert changed.startswith(first) and first == backup.read_bytes()
    assert decode(changed)['generation_metadata']['translations']['c2'] == '改译文'
    assert 'c2' not in decode(first)['generation_metadata'].get('translations', {})
    raw = bytearray(changed)
    for at in range(len(changed)):
        # The only valid shorter file ends exactly at the preceding seal.
        prefix = changed[:at]
        if at == len(first):
            assert prefix == first and decode(prefix) == decode(first)
        else:
            with pytest.raises(ValueError):
                decode(prefix)
        assert complete_part(prefix) == (first if at >= len(first) else None), at
        raw[at] ^= 1 << (at % 8)
        damaged = bytes(raw)
        raw[at] = changed[at]
        with pytest.raises(ValueError) as refusal:
            decode(damaged)
        expected = None if at < len(first) or isinstance(refusal.value, NewerProject) else first
        assert complete_part(damaged) == expected, at
    assert target.read_bytes() == changed and backup.read_bytes() == first
    print('verified byte positions', len(changed), 'previous boundary', len(first))
