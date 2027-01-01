"""A script conversion and the speaker/recut rows it owns share a Rust history step."""
import copy
import pytest

from tests.test_highlight_recut_state import recording, first
from tests.writer_desk import Desk, needs_writer
from twobyteasr.projects.save_ownership import access
from twobyteasr.recognition.speaker_recovery import apply_candidate_role, load_candidate_snapshot
from twobyteasr.studio.studio_chinese_script import convert_project
from twobyteasr.studio.unified_caption_lock import _SetCaptionLocks
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.timeline.studio_commands import SetCandidateRoleCommand, merge_cues_command
from twobyteasr.timeline.studio_edit_commands import restore_full_sequence_command


@pytest.mark.parametrize('layer', ['original', 'translation'])
@pytest.mark.parametrize('hidden', ['speaker', 'cut'])
def test_convert_while_held_is_one_undo_step_and_obeys_single_lock(tmp_path, monkeypatch, layer, hidden):
    needs_writer()
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    source = recording()
    for cue in source.cues:
        st.set_manual(source, cue.id, '这里说话')
    def role(value):
        return lambda p: SetCandidateRoleCommand(p, apply_candidate_role(
            p, load_candidate_snapshot(p), 'PASSER', value))

    # Locking before Ignore would correctly reject the whole speaker operation.
    if hidden == 'speaker':
        role('ignore')(source).redo()
        assert all(c.speaker_id != 'PASSER' for c in source.cues)
    source.studio_state['locked_cue_ids'] = ['pass2']
    desk = Desk(source.to_dict(), tmp_path / 'held.2byteproj', rust=True)

    def values():
        with access(desk.project):
            p = desk.project
            return copy.deepcopy((p.cues, p.studio_state.get('generated_edit_caption_stash'),
                                  p.generation_metadata.get('speaker_recovery'), st.snapshot(p),
                                  p.studio_state.get('set_aside_edits')))
    try:
        if hidden == 'cut':
            desk.push(first)
        before = values()
        with access(desk.project):
            assert convert_project(desk.page, 'zh-Hant', layer=layer)
        after = values()
        assert after != before
        desk.stack.undo()
        assert values() == before
        desk.stack.redo()
        assert values() == after
        desk.save()
        desk.reopen()
        assert values() == after
        if hidden == 'speaker':
            # Restoring the speaker inserts a locked destination. Inspect the surviving
            # held records directly, and check that the writer refuses this insertion.
            recovery = after[2]
            rows = {row['id']: row['text'] for row in recovery['cue_cache']['PASSER']}
            if layer == 'original':
                assert rows['pass2'] == '等一下说话' and rows['pass3'] == '走了再见'
                assert after[4]['edits'][-1]['kind'] == 'script'
                assert after[4]['edits'][-1]['script'] == 'zh-Hant'
                # The archive stays unchanged. Replay it on a separate draft as restoration does.
                with access(desk.project):
                    draft = apply_candidate_role(desk.project, load_candidate_snapshot(desk.project),
                                                 'PASSER', 'unconfirmed')
                replayed = {cue.id: cue.text for cue in draft.cues}
                assert replayed['pass2'] == '等一下说话' and replayed['pass3'] == '走了再見'
            else:
                records = after[3]['translation_records']['records']
                assert records['pass2']['text'] == '这里说话' and records['pass3']['text'] == '這裡說話'
            with pytest.raises(RuntimeError, match='锁定'):
                desk.push(role('unconfirmed'))
            assert values() == after
            return
        desk.push(role('unconfirmed') if hidden == 'speaker' else restore_full_sequence_command)
        cues, _, _, data, _ = values()
        texts = {row.id: row.text for row in cues}
        if layer == 'original':
            assert texts['pass3'] == '走了再見'
            assert texts['pass2'] == '等一下说话'
        else:
            assert data['translations']['pass3'] == '這裡說話'
            assert data['translations']['pass2'] == '这里说话'
    finally:
        desk.close()


def test_legacy_lock_unlock_round_trip_and_merged_translation(tmp_path, monkeypatch):
    needs_writer()
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    p = recording()
    p.studio_state['subtitle_track_locks'] = ['translation']
    desk = Desk(p.to_dict(), tmp_path / 'legacy.2byteproj', rust=True)
    try:
        before = desk.head
        desk.push(lambda p: merge_cues_command(p, ['host1', 'pass1']))
        assert desk.head == before
        desk.push(lambda p: _SetCaptionLocks(p, None, [], False))
        assert desk.head != before
        desk.stack.undo()
        assert desk.head == before
        with access(desk.project):
            assert desk.project.studio_state['subtitle_track_locks'] == ['translation']
            assert 'locked_speakers' not in desk.project.studio_state
        desk.stack.redo()
        desk.save()
        desk.reopen()
        with access(desk.project):
            assert not desk.project.studio_state.get('subtitle_track_locks')
    finally:
        desk.close()
