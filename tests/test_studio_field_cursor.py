"""Bound sessions must navigate Rust history without retaining a second undo stack."""

import pytest

from tests.test_unified_native_lifecycle import shell, edge
from twobyteasr.caption_style.bilingual_layout import BilingualSettings
from twobyteasr.projects.document_read import read_cues, read_value
from twobyteasr.projects.studio_project import load_project, save_project_revision
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.unified_document import bind, release, verify_export
from twobyteasr.studio.history_drawer_ui import HistoryStack, journal
from twobyteasr.studio.native_intent import FieldCursor
from twobyteasr.studio.speaker_name_controls import SetSpeakerNamesCommand
from twobyteasr.studio.studio_bilingual import SetBilingualDisplayCommand
from twobyteasr.studio.studio_punctuation import SetMathFormulasCommand
from twobyteasr.studio.unified_caption_lock import _SetCaptionLocks
from twobyteasr.timeline.studio_caption_timeline import SetCaptionRippleCommand
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, delete_cues_command
from twobyteasr.timeline.studio_media_commands import TrackStateCommand
from twobyteasr.timeline.studio_track_gain import gain_command, toggle_lock_command


def forbidden():
    raise AssertionError('Qt command replayed')


@pytest.mark.parametrize('factory', [
    lambda p: gain_command(p, 'A1', 2),
    lambda p: toggle_lock_command(p, 'A1'),
    lambda p: TrackStateCommand(p, 'mute', lambda draft: setattr(draft.video_tracks[0], 'muted', True)),
    lambda p: TrackStateCommand(p, 'solo', lambda draft: setattr(draft.video_tracks[0], 'soloed', True)),
    lambda p: TrackStateCommand(p, 'lock', lambda draft: setattr(draft.video_tracks[0], 'locked', True)),
    lambda p: _SetCaptionLocks(p, None, ['S00'], True),
    lambda p: SetCaptionRippleCommand(p, 'S00', False),
    lambda p: SetSpeakerNamesCommand(p, True),
    lambda p: SetMathFormulasCommand(p, True),
    lambda p: SetBilingualDisplayCommand(p, BilingualSettings(mode='bilingual')),
])
def test_no_python_command_on_either_direction(shell, factory, monkeypatch):
    page, core = shell
    p, stack = page.project, page.undo_stack
    original = core.client.request('studio_snapshot')
    command = factory(p)
    monkeypatch.setattr(command, 'redo', forbidden)
    monkeypatch.setattr(command, 'undo', forbidden)
    stack.push(command)
    head = core.head
    assert head != 'root'
    assert journal(p)['nodes'][head]['rust_fields_v1']
    assert isinstance(stack.command(0), FieldCursor)
    changed = core.client.request('studio_snapshot')
    assert original != changed
    verify_export(p)
    stack.undo()
    assert core.head == 'root' and core.client.request('studio_snapshot') == original
    verify_export(p)
    stack.redo()
    assert core.head == head and core.client.request('studio_snapshot') == changed
    verify_export(p)


def test_branch_save_reopen_and_mixed_checkout(shell, tmp_path):
    page, core = shell
    p, stack = page.project, page.undo_stack
    stack.push(gain_command(p, 'A1', 2))
    first = core.head
    edge(page, core)
    second = core.head
    stack.undo()
    stack.push(gain_command(p, 'A1', 4))
    right = core.head
    dest, _ = save_project_revision(capture_manual_save(page, p, 4), tmp_path/'fields.2byteproj', compact=True)
    release(p)
    page.project = p = load_project(dest, apply_annotations=False)
    bind_studio_reader(p)
    core = bind(p)
    stack = page.undo_stack = HistoryStack(page)
    assert core.head == right and journal(p)['nodes'][first]['rust_fields_v1']
    assert stack.checkout(second)
    assert read_cues(p)[0].start_ms == 58000
    assert read_value(p,'studio_state','audio_track_gain_db') == {'A1':2}
    verify_export(p)
    stack.undo()
    assert core.head == right
    assert read_value(p,'studio_state','audio_track_gain_db') == {'A1':4}
    assert read_cues(p)[0].start_ms == 60000
    verify_export(p)


def test_compatibility_cursor_replays_only_rust_receipt(shell, monkeypatch):
    page, core = shell
    p, stack = page.project, page.undo_stack
    before = core.client.request('studio_snapshot')
    command = SetCueFieldsCommand(p, 'c2', {'text':'changed'}, 'text')
    stack.push(command)
    monkeypatch.setattr(command, 'redo', forbidden)
    monkeypatch.setattr(command, 'undo', forbidden)
    assert not hasattr(stack.command(0), 'commands')
    after = core.client.request('studio_snapshot')
    assert after['cues'][2]['text'] == 'changed'
    stack.undo()
    assert read_cues(p)[2].text == 'Line 2'
    assert core.client.request('studio_snapshot') == before
    verify_export(p)
    stack.redo()
    assert read_cues(p)[2].text == 'changed'
    assert core.client.request('studio_snapshot') == after
    verify_export(p)


def test_unmanaged_splice_round_trip(shell):
    page, core = shell
    p, stack = page.project, page.undo_stack
    before = core.client.request('studio_snapshot')
    stack.push(delete_cues_command(p, ['c2']))
    assert len(read_cues(p)) == 49
    assert isinstance(stack.command(0), FieldCursor)
    stack.undo()
    assert core.client.request('studio_snapshot') == before
    assert len(read_cues(p)) == 50
    verify_export(p)
    stack.redo()
    assert len(read_cues(p)) == 49
    verify_export(p)

def test_stale_managed_text_rejected_before_write_and_cursors_merge(shell, monkeypatch):
    page, core = shell
    p, stack = page.project, page.undo_stack
    stale = SetCueFieldsCommand(p, 'c1', {'text':'stale'}, 'text')
    first = SetCueFieldsCommand(p, 'c1', {'text':'a'}, 'text')
    monkeypatch.setattr(first, 'redo', forbidden)
    stack.push(first)
    with pytest.raises(ValueError, match='已改变'):
        stack.push(stale)
    second = SetCueFieldsCommand(p, 'c1', {'text':'ab'}, 'text')
    stack.push(second)
    assert stack.count() == 1 and core.client.revision == 2
    assert read_cues(p)[1].text == 'ab'
    stack.undo()
    assert core.head == 'root' and read_cues(p)[1].text == 'Line 1'
    verify_export(p)
    stack.redo()
    assert read_cues(p)[1].text == 'ab'
    verify_export(p)


@pytest.mark.parametrize('native', [False, True])
def test_failed_projection_can_still_save_previous_and_next_branch(shell, monkeypatch, tmp_path, native):
    from twobyteasr.studio import field_projection, native_intent
    page, core = shell
    p, stack = page.project, page.undo_stack
    stack.push(gain_command(p,'A1',1))
    sibling=core.head
    stack.undo()
    stack.push(gain_command(p,'A1',2))
    parent=core.head
    before=core.client.request('studio_snapshot')
    status=core.client.request('studio_status')
    prior=core.freeze()
    def fail(*a,**kwargs):
        assert core.head != parent
        raise ValueError('projection fault')
    with monkeypatch.context() as m:
        m.setattr(native_intent if native else field_projection,
                  'project_patch' if native else 'project_records',fail)
        with pytest.raises(ValueError,match='projection fault'):
            if native:
                edge(page,core)
            else:
                stack.push(gain_command(p,'A1',4))
    assert not core.broken and core.head == parent
    assert core.client.request('studio_snapshot') == before
    now=core.client.request('studio_status')
    assert now['edges'] == status['edges'] and now['history_bytes']==status['history_bytes']
    verify_export(p)
    dest,_=save_project_revision(capture_manual_save(page,p,10),tmp_path/'recovered.2byteproj',compact=True)
    assert parent in journal(load_project(dest,apply_annotations=False))['nodes']
    assert set(prior.read()['persistence_sha256']['journal'])=={parent,sibling}
    stack.push(gain_command(p,'A1',3))
    verify_export(p)
    assert stack.checkout(sibling)
    assert read_value(p,'studio_state','audio_track_gain_db')=={'A1':1}
    verify_export(p)


def test_gain_reject_never_publishes(shell, monkeypatch):
    page, core = shell
    p, stack = page.project, page.undo_stack
    command = gain_command(p, 'A1', 1)
    def refuse(*args):
        assert not read_value(p,'studio_state','audio_track_gain_db')
        raise RuntimeError('rejected')
    monkeypatch.setattr(core, 'commit', refuse)
    with pytest.raises(RuntimeError, match='rejected'):
        stack.push(command)
    assert not read_value(p,'studio_state','audio_track_gain_db')
    assert stack.count() == 0 and core.head == 'root'

def test_cut_then_delete_then_undo_to_start(shell):
    page, core = shell
    p, stack = page.project, page.undo_stack
    edge(page, core)
    stack.push(delete_cues_command(p, ['c2']))
    assert len(read_cues(p)) == 49
    stack.undo()
    stack.undo()
    assert core.head == 'root' and len(read_cues(p)) == 50
    assert read_cues(p)[0].start_ms == 60000
    verify_export(p)
    stack.redo()
    stack.redo()
    assert len(read_cues(p)) == 49 and read_cues(p)[0].start_ms == 58000
    verify_export(p)


def test_batch_typing_observer_replays_evidence(shell):
    from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand
    page, core = shell
    p, stack = page.project, page.undo_stack
    observed = []
    def observe(cmd, undone):
        assert isinstance(cmd, BatchReplaceTextCommand)
        observed.append((undone, dict(cmd.before), dict(cmd.after)))
    replace = {'c0':'changed 0','c1':'changed 1'}
    command = BatchReplaceTextCommand(p, replace, learning_observer=observe)
    stack.push(command)
    stack.undo()
    stack.redo()
    assert observed == [(undone, {'c0':'Line 0','c1':'Line 1'}, replace) for undone in (False,True,False)]
    verify_export(p)
