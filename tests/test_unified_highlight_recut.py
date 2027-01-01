"""The accepted Rust document, Python timeline and the reopened file show the same highlight."""
from tests.test_highlight_recut_state import recording, first, second, snapshot
from tests.writer_desk import Desk, needs_writer
from twobyteasr.projects.save_ownership import access
from twobyteasr.timeline.studio_commands import AssignSpeakerCommand, SetCueFieldsCommand, SetCueTranslationCommand
from twobyteasr.timeline.studio_edit_commands import restore_full_sequence_command


def test_accepted_highlight_survives_recuts_and_checkout(tmp_path, monkeypatch):
    needs_writer()
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    desk = Desk(recording().to_dict(), tmp_path / 'recut.2byteproj', rust=True)

    def checked():
        assert desk.session and desk.session.head == desk.head
        with access(desk.project):
            result = snapshot(desk.project)
        for key, start, end, text, owner, *_ in result[0]:
            row = desk.session.client.request('get', id='cue:' + key)
            assert (row['start'], row['end'], row['text'], row['track']) == (start, end, text, owner)
        return result

    try:
        original = checked()
        desk.push(first)
        desk.push(lambda p: AssignSpeakerCommand(p, ['pass1', 'pass2'], 'GUEST'))
        desk.push(lambda p: SetCueFieldsCommand(p, 'pass1', {'text': '手工修订'}, '改稿'))
        desk.push(lambda p: SetCueTranslationCommand(p, 'pass1', 'edited by hand'))
        desk.push(lambda p: SetCueTranslationCommand(p, 'pass2', ''))
        a, cut_a = desk.head, checked()
        desk.push(second)
        b, cut_b = desk.head, checked()
        assert [row[0] for row in cut_b[0]] == ['guest1', 'pass3']
        desk.push(restore_full_sequence_command)
        back, full = desk.head, checked()
        assert full[4] is None and full[2] == original[2] and full[5] == original[5]
        assert full[0][1][:6] == ('pass1', 5000, 5750, '手工修订', 'GUEST', 'edited by hand')
        assert full[0][3][:6] == ('pass2', 20_000, 21_250, '等一下说话', 'GUEST', None)
        assert full[0][3][-1] == original[0][3][-1] and full[1]['pass2']['cleared']
        desk.stack.undo()
        assert checked() == cut_b
        desk.stack.redo()
        assert checked() == full
        desk.save()
        desk.reopen()
        assert checked() == full
        for target, expected in ((a, cut_a), (b, cut_b), (back, full)):
            assert desk.stack.checkout(target)
            assert checked() == expected
    finally:
        desk.close()


def test_a_removed_speaker_is_in_the_same_history_step_as_returning_captions(tmp_path, monkeypatch):
    needs_writer()
    from tests.test_a_speaker_set_aside_comes_back_in_place import people
    from twobyteasr.timeline.studio_track_delete import DeleteSubtitleTracksCommand
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    desk = Desk(recording().to_dict(), tmp_path / 'roster.2byteproj', rust=True)
    try:
        original = people(desk.project)
        desk.push(first)
        desk.push(lambda p: DeleteSubtitleTracksCommand(p, {'PASSER'}))
        removed = desk.head
        assert 'PASSER' not in people(desk.project)
        desk.push(restore_full_sequence_command)
        full = desk.head
        assert people(desk.project) == original
        desk.stack.undo()
        assert 'PASSER' not in people(desk.project)
        desk.stack.redo()
        desk.save()
        desk.reopen()
        assert people(desk.project) == original
        assert desk.stack.checkout(removed) and 'PASSER' not in people(desk.project)
        assert desk.stack.checkout(full) and people(desk.project) == original
    finally:
        desk.close()


def test_ignored_speaker_takes_back_their_uncut_words_and_translation(tmp_path, monkeypatch):
    needs_writer()
    from twobyteasr.recognition.speaker_recovery import apply_candidate_role, load_candidate_snapshot
    from twobyteasr.timeline.studio_commands import SetCandidateRoleCommand
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    desk = Desk(recording().to_dict(), tmp_path / 'hidden.2byteproj', rust=True)

    def role(value):
        return lambda p: SetCandidateRoleCommand(
            p, apply_candidate_role(p, load_candidate_snapshot(p), 'PASSER', value))

    def rows_and_translations():
        with access(desk.project):
            return snapshot(desk.project)[:2]

    try:
        initial = rows_and_translations()
        desk.push(first)
        desk.push(role('ignore'))
        desk.push(second)
        desk.push(restore_full_sequence_command)
        away = desk.head
        assert all(row[4] != 'PASSER' for row in rows_and_translations()[0])
        desk.save()
        desk.reopen()
        desk.push(role('unconfirmed'))
        returned = desk.head
        assert rows_and_translations() == initial
        desk.stack.undo()
        assert desk.head == away
        desk.stack.redo()
        assert desk.head == returned and rows_and_translations() == initial
        desk.save(generation=2)
        desk.reopen()
        assert desk.stack.checkout(away)
        assert desk.stack.checkout(returned) and rows_and_translations() == initial
    finally:
        desk.close()
