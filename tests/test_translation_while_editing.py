"""The person goes on editing while an answer is out.

One rule decides each caption on its own: the answer belongs to a caption and its words. Still there and saying the same,
it is written; changed, gone, locked or worded by the person meanwhile, it is not, and the captions beside it do not care.
"""
from copy import deepcopy

import pytest

from scripts.fixed_ai_service import FixedAIService
from tests import translation_layers as walk
from tests.translation_layers import LINES, SAID


@pytest.fixture
def service(monkeypatch):
    found = FixedAIService(SAID)
    walk.use(found, monkeypatch)
    yield found
    found.close()


def text(page, cue_id, words):
    assert page.cue_controller.set_text(cue_id, words)


def key(action, at):
    def act(page):
        from twobyteasr.timeline.studio_clip_edit import push_playhead_edit
        push_playhead_edit(page.undo_stack, page.project, action, at, page=page)
    return act


def deleted(page):
    from twobyteasr.timeline.studio_commands import delete_cues_command
    page.undo_stack.push(delete_cues_command(page.project, ['c4']))


def hidden(page):
    page.timeline.hidden_speakers.add('S01')
    page.timeline.update()


def renamed(page):
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.timeline.studio_commands import SpeakerStateCommand
    rows = deepcopy(page.project.speakers)
    rows[0].name = 'Someone else'
    page.undo_stack.push(SpeakerStateCommand(page.project, rows, deepcopy(list(read_cues(page.project))), 'rename'))


def moved(page):
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.timeline.studio_commands import BatchTimingCommand
    page.undo_stack.push(BatchTimingCommand(page.project, {cue.id: (cue.start_ms + 150, cue.end_ms + 150) for cue in read_cues(page.project)}))


def lock(page, locked):
    from twobyteasr.studio.unified_caption_lock import toggle
    toggle(page.timeline, {'S01'}, locked=locked)


def locked(page):
    lock(page, False)
    assert page.timeline.locked_speakers == {'S01'}


def locked_and_unlocked(page):
    lock(page, False)
    lock(page, True)
    assert not page.timeline.locked_speakers


def edited_and_undone(page):
    text(page, 'c2', 'Something else')
    page.undo_stack.undo()


def undone_and_redone(page):
    page.undo_stack.undo()
    page.undo_stack.redo()


def recognised_again(page):
    page._recognition_replace_baseline_ids = set(LINES)
    page.apply_recognition_cue_delta(dict(source_path=page.project.media.path, state='final', cues=[
        dict(id=f'new-{i}', start_ms=i * 1200, end_ms=i * 1200 + 900, text=words) for i, words in enumerate(('Good day all', 'Open the gate'))]))
    assert {cue.id for cue in page.project.cues} == {'new-0', 'new-1'}


def other_language_shown(page):
    page._set_bilingual_mode(True)
    page.cue_model.set_text_layer('original')


def saved(page):
    walk.save(page, 'while the answer is out')


EDITS = {
    'nothing': lambda page: None,
    'the words of one caption': lambda page: text(page, 'c2', 'Watch the other side'),
    'a translation by hand': lambda page: page.cue_controller.set_translation('c3', '我自己写的'),
    'a caption is deleted': deleted,
    'two captions are joined': lambda page: page.cue_controller.merge_pair('c1', 'c2'),
    'a caption is split': lambda page: page.cue_controller.split_at('c5', 6500),
    'a speaker is hidden': hidden,
    'a speaker is renamed': renamed,
    'Q': key('ripple_start', 2900),
    'W': key('ripple_end', 2900),
    'a cut': key('split', 2900),
    'everything moves': moved,
    'the view changes': other_language_shown,
    'an earlier edit is undone': lambda page: page.undo_stack.undo(),
    'an earlier edit is undone and redone': undone_and_redone,
    'an edit is made and undone': edited_and_undone,
    'a track is locked': locked,
    'a track is locked and unlocked': locked_and_unlocked,
    'the film is recognised again': recognised_again,
    'the project is saved': saved,
}
HANDS_OFF = {'a translation by hand': {'c3': '我自己写的'}, 'a track is locked': dict.fromkeys(('c1', 'c3', 'c5', 'c7'), '')}


SAID = {**SAID, 'Edited before the run': '开始之前改过的'}


def expected(before, now, hands_off):
    """Worked out from the words alone, not from what the program says it dropped."""
    return {cue_id: hands_off[cue_id] if cue_id in hands_off else
            SAID[row['text']] if cue_id in before and before[cue_id]['text'] == row['text'] else ''
            for cue_id, row in now.items()}


@pytest.mark.parametrize('edit', EDITS)
def test_answers_are_written_caption_by_caption(tmp_path, monkeypatch, service, edit):
    walk.needs_writer()
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        text(page, 'c6', 'Edited before the run')
        sent = walk.agree(page, 'before')
        service.gate.clear()
        dialog = walk.window(page, 'all')
        dialog.start_button.click()
        assert service.wait(1)
        EDITS[edit](page)
        walk.pump(.3)
        edited = walk.agree(page, 'edited')
        count = page.undo_stack.count()
        service.gate.set()
        walk.settle(dialog)
        told = (dialog.status.text(), dict(dialog._result.discarded) if dialog._result else None)
        walk.closed(page)
        after = walk.agree(page, 'the answer came')
        want = expected(sent, edited, HANDS_OFF.get(edit, {}))
        assert {cue_id: row['translation'] for cue_id, row in after.items()} == want, told
        assert {cue_id: row['text'] for cue_id, row in after.items()} == {cue_id: row['text'] for cue_id, row in edited.items()}
        assert service.paid == 8, service.asked
        if any(want.values()) and page.undo_stack.count() > count:
            walk.back_and_forth(page, edited, after, edit)
        after, path, _kind = walk.everywhere(page, edit, tmp_path)
    with walk.opened(path, monkeypatch) as page:
        walk.same(walk.agree(page, 'opened again'), after, f'{edit}: opened again')


@pytest.mark.parametrize('edit', ['the words of one caption', 'a speaker is renamed', 'everything moves', 'a track is locked', 'Q'])
def test_one_caption_sent_alone(tmp_path, monkeypatch, service, edit):
    """「重翻此句」, with the edit somewhere else: its answer is kept and the window does not say more than it did."""
    walk.needs_writer()
    from twobyteasr.studio.translation_actions import retranslate_cue
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        service.gate.clear()
        assert retranslate_cue(page, 'c4')
        assert service.wait(1)
        EDITS[edit](page)
        walk.pump(.3)
        edited = walk.agree(page, 'edited')
        service.gate.set()
        assert walk.pump(30, lambda: 'c4' not in page._retranslating_cue_ids)
        after = walk.agree(page, 'the answer came')
        assert after == {**edited, 'c4': dict(text=LINES['c4'], translation=SAID[LINES['c4']], record=SAID[LINES['c4']], origin='ai', status=None)}, \
            page.save_state.text()
        walk.everywhere(page, edit, tmp_path)
