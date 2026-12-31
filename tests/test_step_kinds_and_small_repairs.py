"""Small things of everyday editing that went wrong in the version with the writer, or in both. Each test failed before its repair."""
import os

import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QMenu, QPushButton, QSpinBox

from tests.studio_layers import opened, select
from tests.test_everyday_actions import film, pump
from tests.writer_desk import needs_writer


@pytest.fixture
def page(tmp_path, monkeypatch):
    needs_writer()
    with opened(film(tmp_path), monkeypatch) as page:
        page.activateWindow()
        QApplication.processEvents()
        yield page


def sizes(page):
    from twobyteasr.caption_style.scoped_style import effective_layer_style
    from twobyteasr.projects.document_read import read_cues
    return {cue.id: effective_layer_style(page.project, cue, 'original').font_size for cue in read_cues(page.project)}


def test_a_save_into_a_folder_that_refuses_ends_at_once(tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import _atomic_json_write
    from twobyteasr.storage.temporary_file import beside
    tried, real = [], os.open

    def refuse(path, flags, *rest, **named):
        if str(path).endswith('.tmp'):
            tried.append(path)
            assert len(tried) < 5, 'tries for ever'
            raise PermissionError(13, 'no', path)
        return real(path, flags, *rest, **named)
    monkeypatch.setattr(os, 'open', refuse)
    for write in (lambda: beside(tmp_path/'a'), lambda: _atomic_json_write(tmp_path/'p.json', {})):
        tried.clear()
        with pytest.raises(PermissionError):
            write()
        assert len(tried) == 1


def test_enter_in_the_time_box_gives_the_keys_back_to_the_timeline(page):
    page.timecode_input.setFocus()
    assert page.timecode_input.hasFocus()
    page.timecode_input.setText('00:05.000')
    page._go_to_timecode()
    assert page.timeline.hasFocus() and int(page.timeline.playhead_ms) == 5000


def test_a_step_on_the_stack_says_what_it_is_made_of(page):
    from twobyteasr.studio.native_intent import made_of
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, SetCueTranslationCommand
    page.undo_stack.push(SetCueFieldsCommand(page.project, 'two', {'text': 'other'}, 'typed'))
    step = page.undo_stack.command(page.undo_stack.index() - 1)
    assert made_of(step, SetCueFieldsCommand) and not made_of(step, SetCueTranslationCommand)
    from twobyteasr.studio.listen_check_ui import _text_before_edit
    assert _text_before_edit(page, 'two') == 'second words'


def scope(page, which):
    """Press one of 当前 / 说话人 / 全片, as a click does."""
    choice = page.style_scope
    index = next(i for i, (_label, data) in enumerate(choice._items) if data == which)
    choice._buttons[index].click()
    pump(.1)


def resize(page, size):
    page.style_font_size.setValue(size)
    pump(.1)
    page.style_controller._commit_style_now()
    pump(.2)


@pytest.mark.parametrize('then', ['nothing', 'another edit', 'done again'])
def test_a_size_that_was_taken_back_is_not_put_on_the_other_captions(page, then):
    """说话人 and 全片 repeat the last change of the panel. One that was undone is not one."""
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    page.select_cue('one')
    pump(.3)
    scope(page, 'current')
    before = sizes(page)
    resize(page, before['one'] + 20)
    changed = dict(before, one=before['one'] + 20)
    assert sizes(page) == changed
    page.undo_stack.undo()
    pump(.2)
    assert sizes(page) == before
    if then == 'another edit':
        page.undo_stack.push(SetCueFieldsCommand(page.project, 'three', {'text': 'other'}, 'typed'))
        pump(.2)
    elif then == 'done again':
        page.undo_stack.redo()
        pump(.2)
    scope(page, 'all')
    pump(.3)
    assert sizes(page) == (before if then != 'done again' else {key: before['one'] + 20 for key in before})


def test_batch_timing_can_be_applied(page, monkeypatch):
    """The writer's captions are handed out anew at every look; the window compared the objects."""
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.studio import studio_batch_timing
    seen = []

    def use(dialog):
        dialog.show()
        next(spin for spin in dialog.findChildren(QSpinBox) if spin.objectName().endswith('_shift')).setValue(200)
        scope = next(box for box in dialog.findChildren(QComboBox) if box.findData('all') >= 0)
        scope.setCurrentIndex(scope.findData('all'))
        apply = dialog.findChild(QPushButton, 'ApplyBatchCaptionTiming')
        assert pump(5, apply.isEnabled)
        apply.click()
        seen.append(dialog.result())
        return dialog.result()
    before = {cue.id: cue.start_ms for cue in read_cues(page.project)}
    monkeypatch.setattr(QDialog, 'exec', use)
    studio_batch_timing.show(page)
    assert seen == [QDialog.DialogCode.Accepted]
    assert {cue.id: cue.start_ms for cue in read_cues(page.project)} == {key: at + 200 for key, at in before.items()}


def test_a_caption_opened_from_a_menu_takes_the_letters_typed_next(page):
    from twobyteasr.studio.studio_translation_edit import build_cue_list_menu, edit_translation
    page.cue_controller.set_translation('two', 'Second words')
    edit_translation(page, 'two')
    pump(.2)
    assert page._editing_has_focus()
    for words in ('编辑译文', '编辑原文'):
        page.activateWindow()
        page.timeline.setFocus()
        assert pump(3, lambda: not page.subtitle_edit_input.hasFocus())
        menu = QMenu(page)
        build_cue_list_menu(page, menu, 'two')
        next(action for action in menu.actions() if action.text() == words).trigger()
        pump(.2)
        assert page.subtitle_edit_input.hasFocus() and page._editing_has_focus(), words


def test_the_list_menu_can_be_opened_again(page):
    from twobyteasr.studio.translation_actions import add_actions
    menu, failed = QMenu(page), []
    import sys
    hook, sys.excepthook = sys.excepthook, lambda *error: failed.append(error[1])
    try:
        for _ in range(3):
            menu.clear()
            add_actions(page, menu)
            menu.aboutToShow.emit()
    finally:
        sys.excepthook = hook
    assert not failed and menu.actions()[0].isEnabled() == bool(page.selected_cue_ids())


def test_turning_a_clip_between_two_keys_of_its_size_leaves_the_size_alone(page):
    """The number boxes stood still while the playhead moved; the next edit took the old number for a change."""
    from twobyteasr.studio import video_property_keys as keys
    track, clip = page.project.video_tracks[0], page.project.video_tracks[0].clips[0]
    select(page, track, clip)
    curves = lambda: dict((page.project.video_tracks[0].clips[0].effects or {}).get(keys.MOTION) or {})
    pump(.3)
    page._seek(2.0)
    pump(.3)
    keys.toggle_keys(page, ('scale_x', 'scale_y'), '缩放')
    page._seek(8.0)
    pump(.3)
    page.video_scale_x.setValue(150)
    page.video_scale_x.editingFinished.emit()
    pump(.4)
    before = curves()
    assert [point[0] for point in before['scale_x']] == [2000, 8000], before
    page._seek(5.0)
    assert pump(3, lambda: abs(page.video_scale_x.value() - 125) < .5), page.video_scale_x.value()
    page.video_rotation.setValue(10)
    page.video_rotation.editingFinished.emit()
    pump(.4)
    assert {key: value for key, value in curves().items() if key.startswith('scale')} == before
    assert page.project.video_tracks[0].clips[0].transform.rotation == 10


def _music_project(sounds, **more):
    from twobyteasr.projects.studio_project import SubtitleProject
    clip = lambda key, asset, at, end, source: dict(id=key, asset_id=asset, timeline_in_ms=at, timeline_out_ms=end,
                                                    source_in_ms=source, source_out_ms=source + end - at)
    return SubtitleProject.from_dict(dict(
        project_id='p', schema_version=1, media=dict(path='film.mp4', duration_ms=20_000), cues=[],
        media_pool=[dict(asset_id='film', canonical_source='film.mp4', duration_ms=20_000), dict(asset_id='music', canonical_source='m.wav', duration_ms=60_000)],
        video_tracks=[dict(id='V1', name='V1', clips=[clip('v1', 'film', 0, 5000, 0), clip('v2', 'film', 8000, 20_000, 8000)])],
        audio_tracks=[dict(id='A9', name='music', clips=[clip(*row) for row in sounds])], **more))


@pytest.mark.parametrize('sounds, wanted', [
    # One piece plays on over the empty picture, the next one adjoins it: the lane keeps its place.
    ([('m1', 'music', 1000, 10_000, 1000), ('m2', 'music', 10_000, 15_000, 20_000)], [(1000, 10_000), (10_000, 15_000)]),
    # Nothing plays there: what follows comes along with the picture.
    ([('m1', 'music', 1000, 4000, 1000), ('m2', 'music', 10_000, 15_000, 20_000)], [(1000, 4000), (9000, 14_000)]),
])
def test_closing_empty_picture_never_lays_music_over_music(monkeypatch, sounds, wanted):
    from twobyteasr.timeline.studio_clip_edit import _close_over_sound
    project = _music_project(sounds)
    _close_over_sound(project, 7000, 8000)
    assert [(clip.timeline_in_ms, clip.timeline_out_ms) for clip in project.audio_tracks[0].clips] == wanted


def test_a_caption_that_is_very_short_can_be_moved(page):
    from types import SimpleNamespace
    from twobyteasr.timeline.studio_commands import EditCueIntervalsCommand, SetCueFieldsCommand
    from twobyteasr.projects.document_read import read_cues
    page.undo_stack.push(SetCueFieldsCommand(page.project, 'three', {'start_ms': 7000, 'end_ms': 7030}, 'short'))
    to = lambda start, end: {'three': SimpleNamespace(start_ms=start, end_ms=end, speaker_id='S00')}
    page.undo_stack.push(EditCueIntervalsCommand(page.project, to(7300, 7330)))
    assert next((cue.start_ms, cue.end_ms) for cue in read_cues(page.project) if cue.id == 'three') == (7300, 7330)
    with pytest.raises(ValueError, match='50'):
        EditCueIntervalsCommand(page.project, to(7300, 7310))
