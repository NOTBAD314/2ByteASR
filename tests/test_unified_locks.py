"""Synthetic Studio edits only. No account, network, ASR model or real project."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.app import bunny_subtitle_tools as bunny
from twobyteasr.app.bunny_tools import ToolError
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.studio import studio_chinese_script as script
from twobyteasr.timeline import studio_commands as commands
from .test_studio_chinese_script import HANS, HANT, TRADITIONAL, make_project


@pytest.fixture
def desk(monkeypatch):
    app = QApplication.instance() or QApplication([])
    project = make_project([HANS] * 3)
    project.cues[1].speaker_id = 'S00'
    page = SimpleNamespace(project=project, undo_stack=QUndoStack(), timeline=SimpleNamespace(locked_speakers=set()),
                           _changed=lambda: None, cue_controller=SimpleNamespace(model_changed=lambda: None),
                           _speaker_structure_changed=lambda: None)
    project.cues[2].speaker_id = 'S01'
    monkeypatch.setattr(bunny, '_studio', lambda _window: page)
    yield page
    page.undo_stack.clear()
    app.processEvents()


def snapshot(page):
    p = page.project
    return deepcopy((p.cues, p.speakers, p.studio_state, p.generation_metadata, state_for(p).revision,
                     page.undo_stack.index(), page.undo_stack.count()))


def test_bunny_swap_skips_live_locks_and_counts_only_applied_rows(desk):
    desk.timeline.locked_speakers.add('S00')
    args = dict(find='头发', replace='小兔', scope='all')
    message, _ = bunny._replace_text(None, args)
    assert '1 条字幕' in message and '跳过' in message
    assert [c.text for c in desk.project.cues] == [HANS, HANS, HANS.replace('头发', '小兔')]
    desk.undo_stack.undo()
    assert all(c.text == HANS for c in desk.project.cues)
    before = snapshot(desk)
    with pytest.raises(ToolError, match='锁定'):
        bunny._replace_text(None, dict(find='头发', replace='小兔', number=1))
    assert snapshot(desk) == before


def test_bunny_merge_must_not_remove_locked_second_row(desk):
    desk.project.studio_state['locked_cue_ids'] = ['c1']
    before = snapshot(desk)
    with pytest.raises(ToolError, match='锁定'):
        bunny._merge_cues(None, {'from': 1, 'to': 2})
    assert snapshot(desk) == before


def test_destination_lock_refuses_bunny_text_and_speaker_as_a_unit(desk):
    desk.timeline.locked_speakers.add('S01')
    before = snapshot(desk)
    with pytest.raises(ToolError, match='锁定'):
        bunny._edit_cue(None, dict(number=1, text='试', speaker='S01'))
    assert snapshot(desk) == before


def test_find_replace_and_reasr_omit_locked_targets(desk):
    from twobyteasr.studio.studio_find_replace import replace_all, replace_next
    from twobyteasr.studio.studio_reasr_batch import targets_for
    desk.timeline.locked_speakers.add('S00')
    desk.session = SimpleNamespace(project=desk.project, undo_stack=desk.undo_stack, selected_cue_id='c0')
    desk.selected_cue_ids = lambda: ['c0']
    desk.cue_controller = None
    assert [cue.id for cue in targets_for(desk, ('c0', 'c1', 'c2'))] == ['c2']
    assert replace_all(desk, needle='头发', replacement='小兔', scope='all') == (1, 1)
    assert desk.project.cues[0].text == desk.project.cues[1].text == HANS
    assert not replace_next(desk, needle='头发', replacement='小兔', scope='all')
    assert desk.undo_stack.count() == 1


def test_whole_conversion_preserves_locked_original_and_project_default(desk):
    desk.timeline.locked_speakers.add('S00')
    before = snapshot(desk)
    assert script.convert_project(desk, TRADITIONAL)
    assert [(c.text, c.original_text) for c in desk.project.cues] == [(HANS, HANS)] * 2 + [(HANT, HANT)]
    assert desk.project.generation_metadata['language'] == before[3]['language']
    desk.undo_stack.undo()
    assert desk.project.cues == before[0]
    desk.project.studio_state['locked_cue_ids'] = ['c2']
    before = snapshot(desk)
    assert not script.convert_project(desk, TRADITIONAL)
    assert snapshot(desk) == before


def test_translation_layer_lock_does_not_lock_original(desk):
    desk.project.generation_metadata['translations'] = {'c0': HANS}
    desk.project.studio_state['locked_speakers'] = ['translation']
    before = snapshot(desk)
    assert not script.convert_project(desk, TRADITIONAL, layer='translation')
    assert snapshot(desk) == before
    assert script.convert_project(desk, TRADITIONAL, cue_ids=['c0'])
    assert desk.project.cues[0].text == HANT
    assert desk.project.generation_metadata['translations']['c0'] == HANS


@pytest.mark.parametrize('make', [
    lambda p: commands.SetCueFieldsCommand(p, 'c0', {'text': '真'}, '改字'),
    lambda p: commands.SetCueFieldsCommand(p, 'c0', {'text': '真'}, '重识别', origin=commands.MutationOrigin.ASR),
    lambda p: commands.SetCueTranslationCommand(p, 'c0', 'abc'),
    lambda p: commands.BatchReplaceTextCommand(p, {'c0': '真', 'c2': '假'}),
    lambda p: commands.SetCuesFieldsCommand(p, ['c0', 'c2'], {'text': '真'}),
    lambda p: commands.merge_cues_command(p, ['c0', 'c1']),
    lambda p: commands.split_cue_command(p, 'c0', 700, '头发', '干了，之后再说'),
    lambda p: commands.delete_cues_command(p, ['c0', 'c2']),
    lambda p: commands.BatchTimingCommand(p, {'c0': (20, 1200)}),
    lambda p: commands.AssignSpeakerCommand(p, ['c2'], 'S00'),
    lambda p: commands.EditCueIntervalsCommand(p, {'c2': replace(p.cues[2], speaker_id='S00')}),
    lambda p: script.ConvertChineseScriptCommand(p, TRADITIONAL),
])
def test_lock_between_prepare_and_commit_aborts_atomic_command(desk, make):
    command = make(desk.project)
    desk.project.studio_state['locked_speakers'] = ['S00']
    before = snapshot(desk)
    desk.undo_stack.push(command)
    assert snapshot(desk) == before


# ---- 2026-12-25 (F40): nothing locked was written, but the window broke off, or said it was done
def test_a_caption_of_a_locked_voice_is_not_pasted(desk):
    from twobyteasr.timeline.caption_copy_command import PasteCaptionsCommand, capture_captions
    from twobyteasr.timeline.caption_locks import command_blocked
    payload = capture_captions(desk.project, ['c0'])
    assert not command_blocked(desk.project, PasteCaptionsCommand(desk.project, payload, 20_000), desk)
    desk.timeline.locked_speakers.add('S00')
    assert command_blocked(desk.project, PasteCaptionsCommand(desk.project, payload, 20_000), desk)


def test_joining_voices_counts_as_writing_both(desk):
    from twobyteasr.projects.speaker_organization import speaker_edit_command
    from twobyteasr.timeline.caption_locks import command_blocked
    make = lambda: speaker_edit_command(desk.project, ['S01'], target='S00')
    assert not command_blocked(desk.project, make(), desk)
    for lane in ('S00', 'S01'):
        desk.timeline.locked_speakers = {lane}
        assert command_blocked(desk.project, make(), desk), lane


def test_marks_are_added_to_the_open_captions_only(desk):
    from twobyteasr.studio.studio_punctuation import SetPunctuationStyleCommand
    from twobyteasr.subtitle_rules.punctuation_style import MODE_ADD
    desk.project.studio_state['locked_speakers'] = ['S00']
    before = deepcopy([cue.appearance_override for cue in desk.project.cues])
    desk.undo_stack.push(SetPunctuationStyleCommand(desk.project, MODE_ADD))
    assert desk.undo_stack.count() == 1
    assert [cue.appearance_override for cue in desk.project.cues][:2] == before[:2]


def test_a_locked_caption_is_not_said_to_be_laid_out_again(desk):
    from twobyteasr.studio.subtitle_layout_ui import rearrange_now
    said = []
    desk._show_studio_hint = said.append
    desk.timeline.locked_speakers.add('S00')
    assert rearrange_now(desk, ['c0', 'c1']) == 0
    assert len(said) == 1 and '锁定' in said[0] and desk.undo_stack.count() == 0

@pytest.mark.parametrize('reject', [False, True])
def test_replacement_counts_only_accepted_history_at_limit(desk, reject):
    from twobyteasr.studio.studio_find_replace import replace_all, replace_next
    desk.undo_stack.setUndoLimit(1)
    desk.session = SimpleNamespace(project=desk.project, undo_stack=desk.undo_stack, selected_cue_id='c0')
    desk.cue_controller = None
    desk.select_cue = lambda key: setattr(desk.session, 'selected_cue_id', key)
    assert replace_all(desk, needle='头发', replacement='小兔', scope='all') == (3, 3)
    if reject:
        desk.session.undo_stack = SimpleNamespace(index=desk.undo_stack.index, command=desk.undo_stack.command,
                                                  push=lambda command: None)
    assert replace_all(desk, needle='小兔', replacement='大兔', scope='all') == ((0, 0) if reject else (3, 3))
    assert replace_next(desk, needle='小兔' if reject else '大兔', replacement='白兔', scope='all') is not reject
    assert desk.undo_stack.index() == 1
    assert ('小兔' if reject else '白兔') in desk.project.cues[0].text
    desk.undo_stack.undo()
    assert ('头发' if reject else '大兔') in desk.project.cues[0].text

def test_translation_locked_after_preview_rejects_mixed_selection(desk, monkeypatch):
    from twobyteasr.studio.studio_find_replace import apply_occurrences
    from twobyteasr.studio.studio_text_tools import TextOccurrence
    from twobyteasr.studio.subtitle_text_targets import TextTarget
    desk.session = SimpleNamespace(project=desk.project, undo_stack=desk.undo_stack)
    target = TextTarget('c1', 'translation', 'en', 'translation', 'translation')
    hits = [TextOccurrence('c0', 0, HANS[:2], '测试', (0, 2)),
            TextOccurrence('c1', 0, 'hello', 'hi', (0, 5), target=target)]
    desk.timeline.locked_speakers.add('translation')
    before = snapshot(desk)
    monkeypatch.setattr('twobyteasr.studio.subtitle_text_targets.entry_lookup',
                        lambda *a, **k: pytest.fail('locked selection reached materialization'))
    assert apply_occurrences(desk, hits, title='test') == (0, 0)
    assert snapshot(desk) == before

@pytest.mark.parametrize('field', ['locked_speakers', 'subtitle_track_locks'])
@pytest.mark.parametrize('stored', ['record', 'cleared', 'group'])
@pytest.mark.parametrize('count', [2, 3])
def test_merge_rechecks_every_kind_of_translation_link_at_first_redo(desk, field, stored, count):
    from twobyteasr.studio.studio_text_tools import locked_translations, split_locked
    from twobyteasr.subtitle_rules import subtitle_translation as st
    p = desk.project
    if stored == 'group':
        p.cues[1].appearance_override['translation_group'] = {'id':'g', 'text':'a shared line'}
    else:
        st.set_manual(p, 'c1', 'Translated')
        if stored == 'cleared':
            st.set_manual(p, 'c1', '')
        p.generation_metadata.pop('translations', None)
    keys = [c.id for c in p.cues[:count]]
    cmd = commands.merge_cues_command(p, keys)
    p.studio_state[field] = ['translation']
    assert locked_translations(p, p.cues[:count])
    assert 'c1' not in split_locked(p, keys, recut=True)[0]
    before = snapshot(desk)
    desk.undo_stack.push(cmd)
    assert snapshot(desk) == before
    with pytest.raises(ToolError, match='锁定'):
        bunny._merge_cues(None, {'from': 1, 'to': 2})
    assert snapshot(desk) == before


def test_legacy_track_lock_protects_bunny_replace_and_batch_script_until_explicit_unlock(desk):
    from twobyteasr.studio.unified_caption_lock import _SetCaptionLocks
    p = desk.project
    p.studio_state['subtitle_track_locks'] = ['S00']
    orig = [c.text for c in p.cues]
    message, _ = bunny._replace_text(None, dict(find='头发', replace='小兔', scope='all'))
    assert '跳过锁定的字幕 2 条' in message and [c.text for c in p.cues[:2]] == orig[:2]
    desk.undo_stack.undo()
    assert script.convert_project(desk, TRADITIONAL)
    assert [c.text for c in p.cues] == [HANS, HANS, HANT]
    desk.undo_stack.undo()
    desk.undo_stack.push(_SetCaptionLocks(p, None, [], False))
    assert len(script.plan_conversion(p, TRADITIONAL)) == 3
    desk.undo_stack.undo()
    assert 'locked_speakers' not in p.studio_state
    assert p.studio_state['subtitle_track_locks'] == ['S00']


def test_source_conversion_cannot_reconcile_a_locked_translation_or_erase_another_view(desk):
    from twobyteasr.subtitle_rules import subtitle_translation as st
    p = desk.project
    st.set_manual(p, 'c0', '国语')
    p.generation_metadata['translations']['detached'] = '保留记录'
    before = st.snapshot(p)
    p.studio_state['locked_speakers'] = ['translation']
    assert script.convert_project(desk, TRADITIONAL)
    assert st.snapshot(p) == before
    desk.undo_stack.undo()
    p.studio_state['locked_speakers'] = []
    assert script.convert_project(desk, TRADITIONAL, layer='translation', cue_ids=['c0'])
    assert p.generation_metadata['translations'] == {'c0':'國語', 'detached':'保留记录'}
    desk.undo_stack.undo()
    assert st.snapshot(p) == before


def test_new_translation_lock_also_protects_source_hash_refresh(desk):
    from twobyteasr.subtitle_rules import subtitle_translation as st
    st.set_manual(desk.project, 'c0', 'Translated')
    command = script.ConvertChineseScriptCommand(desk.project, TRADITIONAL)
    desk.project.studio_state['subtitle_track_locks'] = ['translation']
    before = snapshot(desk)
    desk.undo_stack.push(command)
    assert snapshot(desk) == before


def test_proofreader_refuses_merge_before_writing_review_records(desk):
    from twobyteasr.glossary import proofread_structure
    from twobyteasr.subtitle_rules import subtitle_translation as st
    st.set_manual(desk.project, 'c1', 'second')
    desk.timeline.locked_speakers.add('translation')
    statuses = []
    rows = {c.id: dict(target=SimpleNamespace(storage='cue', layer='original', cue_id=c.id), base=c.text)
            for c in desk.project.cues}
    review = SimpleNamespace(_live_project=lambda: (desk.project, desk), _by_id=rows,
                            _set_status=statuses.append)
    original = snapshot(desk)
    assert proofread_structure.join(review, ['c0','c1']) == ''
    assert '译文轨已锁定' in statuses[-1] and snapshot(desk) == original


@pytest.mark.parametrize('cleared', [False, True])
def test_translation_lock_at_paste_time_rejects_a_copied_record_but_not_plain_cues(desk, cleared):
    from twobyteasr.timeline.caption_copy_command import capture_captions, PasteCaptionsCommand
    from twobyteasr.subtitle_rules import subtitle_translation as st
    st.set_manual(desk.project, 'c0', 'one')
    if cleared:
        st.set_manual(desk.project, 'c0', '')
    cmd = PasteCaptionsCommand(desk.project, capture_captions(desk.project, ['c0']), 14000)
    desk.project.studio_state['locked_speakers'] = ['translation']
    before = snapshot(desk)
    desk.undo_stack.push(cmd)
    assert snapshot(desk) == before
    plain = PasteCaptionsCommand(desk.project, capture_captions(desk.project, ['c2']), 14000)
    desk.undo_stack.push(plain)
    assert desk.undo_stack.count() == 1


def test_held_caption_follows_current_speaker_lock_and_offers_translation_in_dialog():
    from tests.test_highlight_recut_state import recording, second
    from twobyteasr.subtitle_rules import subtitle_translation as st
    from twobyteasr.timeline.studio_edit_commands import restore_full_sequence_command
    p = recording()
    st.set_manual(p, 'pass1', '这里说话')
    second(p).redo()
    assert not any(c.id == 'pass1' for c in p.cues)
    assert script._has_chinese_translation(p)
    from tests.test_a_speaker_set_aside_comes_back_in_place import give
    give(p, ('PASSER', 'merge:HOST'))
    assert 'PASSER' not in {speaker.id for speaker in p.speakers}
    p.studio_state['locked_speakers'] = ['HOST']
    for layer in ['original', 'translation']:
        assert 'pass1' not in {c.cue_id for c in script.plan_conversion(p, TRADITIONAL, layer=layer)}
    script.ConvertChineseScriptCommand(p, TRADITIONAL).redo()
    p.studio_state['locked_speakers'] = []
    restore_full_sequence_command(p).redo()
    row = next(c for c in p.cues if c.id == 'pass1')
    assert row.speaker_id == 'HOST' and row.text == '看这边'
