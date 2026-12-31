"""Manual source text follows pasted objects across projects, never by row number."""
import json
from types import SimpleNamespace as NS

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project,
)
from twobyteasr.studio import caption_clipboard
from twobyteasr.studio.studio_reasr import protected_reasr_ids
from twobyteasr.timeline.caption_copy_command import capture_captions, PasteCaptionsCommand
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

APP = QApplication.instance() or QApplication([])


def project():
    p = SubtitleProject(StudioMedia('', duration_ms=30000), speakers=[StudioSpeaker('S00')],
                        cues=[StudioCue('a', 100, 1100, '原甲'), StudioCue('b', 1300, 2300, '原乙')])
    p.validate()
    p.render_settings['_cue_domain'] = 'timeline'
    return p


def protected(p):
    return protected_reasr_ids(p, p.cues, ())


def typed(p, key, value):
    SetCueFieldsCommand(p, key, {'text': value}, '修改字幕文字').redo()


def page(p):
    return NS(project=p, selected_cue_ids=lambda: ['a', 'b'], undo_stack=QUndoStack(),
              timeline=NS(active_subtitle_layer='original', playhead_ms=5000,
                          set_subtitle_layer=lambda *_: None, _publish_clip_selection=lambda *_: None))


@pytest.mark.parametrize('same', [False, True])
def test_manual_paste_and_history(tmp_path, monkeypatch, same):
    clipboard = NS()
    clipboard.setMimeData = lambda mime: setattr(clipboard, 'data', mime)
    clipboard.mimeData = lambda: clipboard.data
    monkeypatch.setattr(caption_clipboard, 'QApplication', NS(clipboard=lambda: clipboard))
    source = project()
    typed(source, 'a', '人工甲')
    assert protected(source) == {'a'}
    assert caption_clipboard.copy_captions(page(source))
    target = source if same else project()
    if not same:
        typed(target, 'b', '目標乙')
    old = protected(target)
    desk = page(target)
    assert caption_clipboard.paste_captions(desk)
    added = {c.text: c.id for c in target.cues if c.id not in {'a', 'b'}}
    assert set(added) == {'人工甲', '原乙'}
    key = added['人工甲']
    assert protected(target) == old | {key}
    from twobyteasr.studio.studio_reasr_batch import targets_for
    desk.timeline.locked_speakers = set()
    assert {c.id for c in targets_for(desk, added.values())} == {added['原乙']}
    assert target.studio_state['manual_caption_text'][key] == '人工甲'
    desk.undo_stack.undo()
    assert protected(target) == old
    assert [c.id for c in target.cues] == ['a', 'b']
    desk.undo_stack.redo()
    again = load_project(save_project(target, tmp_path / 'copy.2byteproj'))
    assert protected(again) == old | {key}
    assert not protected_reasr_ids(again, again.cues, (), keep_manual_text=False)
    if not same:
        assert protected(source) == {'a'} and len(source.cues) == 2


def test_clipboard_is_snapshot_and_undo_removes_new_bank():
    source, target = project(), project()
    typed(source, 'a', '人工甲')
    payload = json.loads(json.dumps(capture_captions(source, ['a'])))
    typed(source, 'a', '較新甲')
    cmd = PasteCaptionsCommand(target, payload, 5000)
    cmd.redo()
    assert cmd.outcome['applied']
    key = next(iter(cmd.ids))
    assert protected(target) == {key}
    assert target.studio_state['manual_caption_text'] == {key: '人工甲'}
    cmd.undo()
    assert 'manual_caption_text' not in target.studio_state
    assert source.studio_state['manual_caption_text']['a'] == '較新甲'


def test_legacy_clipboard_does_not_borrow_destination_flags():
    source, target = project(), project()
    typed(target, 'a', '目標甲')
    payload = capture_captions(source, ['a'])
    payload['rows'][0].pop('typed', None)
    command = PasteCaptionsCommand(target, payload, 5000)
    command.redo()
    assert command.outcome['applied'] and protected(target) == {'a'}
    command.undo()
    assert protected(target) == {'a'}


def test_translation_copy_does_not_borrow_original_manual_marker():
    from twobyteasr.subtitle_rules.subtitle_translation import set_manual
    source, target = project(), project()
    typed(source, 'a', '人工甲')
    set_manual(source, 'a', 'English')
    payload = capture_captions(source, ['a'], layer='translation')
    command = PasteCaptionsCommand(target, payload, 5000)
    command.redo()
    assert command.outcome['applied']
    assert not protected(target)
    assert next(c.text for c in target.cues if c.id in command.ids) == 'English'


def test_undo_first_paste_preserves_later_unrelated_manual_entry():
    source, target = project(), project()
    typed(source, 'a', '人工甲')
    command = PasteCaptionsCommand(target, capture_captions(source, ['a']), 5000)
    command.redo()
    assert command.outcome['applied']
    typed(target, 'b', '目標乙')
    command.undo()
    assert target.studio_state['manual_caption_text'] == {'b': '目標乙'}
    command.redo()
    assert protected(target) == {'b'} | command.ids


def test_saved_history_checks_out_without_losing_ownership(tmp_path):
    from PySide6.QtWidgets import QWidget
    from twobyteasr.studio import history_drawer_ui as history
    src = project()
    typed(src, 'b', '來源手打')
    desk = QWidget()
    desk.project = project()
    stack = history.HistoryStack(desk)
    cmd = PasteCaptionsCommand(desk.project, capture_captions(src, ['a', 'b']), 8000)
    stack.push(cmd)
    key = next(c.id for c in desk.project.cues if c.text == '來源手打')
    assert protected(desk.project) == {key}
    stack.undo()
    assert not protected(desk.project)
    stack.redo()
    other = QWidget()
    other.project = load_project(save_project(desk.project, tmp_path / 'history.2byteproj'))
    walker = history.HistoryStack(other)
    head = history.journal(other.project)['head']
    assert walker.checkout(history.ROOT)
    assert not protected(other.project)
    assert walker.checkout(head)
    assert protected(other.project) == {key}
    assert protected(src) == {'b'}
