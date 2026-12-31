"""Changes nobody asked for: a late answer, a box that was only touched, times that stayed behind when the film got shorter.

Found by the QA platform on 2026-12-25 (F30 to F36), each one in the running window. Each test failed before its repair.
"""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from tests.studio_layers import opened, select
from tests.test_everyday_actions import film, pump
from tests.writer_desk import needs_writer
from twobyteasr.timeline.selection_scope import SelectionScope

CHAPTERS = [dict(id='a', start_ms=0, end_ms=4000, title='start'), dict(id='b', start_ms=4000, end_ms=6000, title='middle'),
            dict(id='c', start_ms=6000, end_ms=10_000, title='end')]
MOVING = dict(language_layers=dict(original=dict(keyframes=dict(position_x=[[0, 0.0, 'linear'], [1800, 180.0, 'linear']]))))


@pytest.fixture
def page(tmp_path, monkeypatch):
    needs_writer()
    path = film(tmp_path)
    data = json.loads(path.read_text('utf-8'))
    data['studio_state']['chapter_bar'] = dict(enabled=True, chapters=CHAPTERS)
    data['edit_sequence']['markers'] = [dict(id='m1', time_ms=1000, label='early'), dict(id='m2', time_ms=7500, label='late')]
    next(cue for cue in data['cues'] if cue['id'] == 'two')['transform'] = MOVING
    path.write_text(json.dumps(data, ensure_ascii=False), 'utf-8', newline='\n')
    with opened(path, monkeypatch) as page:
        page.activateWindow()
        QApplication.processEvents()
        yield page


def marks(page):
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    bar = page.project.studio_state['chapter_bar']['chapters']
    return ({row['title']: (row['start_ms'], row['end_ms']) for row in bar},
            {mark.label: mark.time_ms for mark in sequence_of(page.project).markers})


def key(page, action, at):
    from twobyteasr.timeline.studio_clip_edit import push_playhead_edit
    page._seek(at / 1000)
    pump(.2)
    push_playhead_edit(page.undo_stack, page.project, action, at, page=page)
    pump(.2)


def saves(page):
    done = []
    page.project_controller.save(on_finished=lambda path, error: done.append(error))
    assert pump(40, lambda: done) and done[0] is None, done


def test_chapters_and_markers_stay_on_their_pictures(page):
    before = marks(page)
    key(page, 'ripple_start', 2000)
    assert marks(page) == (dict(start=(0, 2000), middle=(2000, 4000), end=(4000, 8000)), dict(early=0, late=5500))
    saves(page)
    page.undo_stack.undo()
    assert marks(page) == before
    saves(page)
    page.undo_stack.redo()
    pump(.2)
    assert marks(page)[0] == dict(start=(0, 2000), middle=(2000, 4000), end=(4000, 8000))
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    page.undo_stack.push(ripple_ranges_command(page.project, [(1500, 4500)], page=page, include_independent_audio=True))
    assert marks(page)[0] == dict(start=(0, 1500), end=(1500, 5000)), 'a chapter that was cut out whole is gone'
    saves(page)


@pytest.mark.skipif(sys.platform != 'win32', reason='folder links of Windows')
def test_a_film_folder_moved_behind_a_link_can_still_be_cut(tmp_path, monkeypatch):
    """FI-5: the media list took the film's real place, the sequence kept the name of the link, every cut was refused."""
    needs_writer()
    import _winapi
    from twobyteasr.studio.native_intent import NativeCursor
    (tmp_path/'shelf').mkdir()
    path = film(tmp_path/'shelf', probed=False)
    path = path.rename(tmp_path/path.name)
    (tmp_path/'shelf').rename(tmp_path/'elsewhere')
    _winapi.CreateJunction(str(tmp_path/'elsewhere'), str(tmp_path/'shelf'))
    with opened(path, monkeypatch) as page:
        key(page, 'ripple_start', 2000)
        assert isinstance(page.undo_stack.command(page.undo_stack.index() - 1), NativeCursor)
        assert {asset.canonical_source for asset in page.project.media_pool} == {str(tmp_path/'shelf'/'film.mkv')}
        saves(page)


def test_a_cut_out_of_the_middle_takes_the_movement_along(page):
    """The caption stays one caption: its words have no times. What is said after the cut kept moving late (F36, third place)."""
    from twobyteasr.caption_style.caption_keyframes import shown
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    base = dict(position_x=0, position_y=0, scale_x=100, scale_y=100, rotation=0)
    place = lambda at: next(shown(cue, 'original', base, at)['position_x'] for cue in read_cues(page.project)
                            if cue.start_ms <= at < cue.end_ms)
    before, after = place(3300), place(4400)
    page.undo_stack.push(ripple_ranges_command(page.project, [(3500, 4100)], page=page))
    pump(.2)
    assert abs(place(3300) - before) < .5 and abs(place(3800) - after) < .5
    page._undo_interactive()
    pump(.2)
    assert abs(place(3300) - before) < .5 and abs(place(4400) - after) < .5
    saves(page)


@pytest.mark.parametrize('how', ['Q in it', 'split'])
def test_the_rest_of_a_moving_caption_goes_on_where_it_was(page, how):
    from twobyteasr.caption_style.caption_keyframes import shown
    from twobyteasr.projects.document_read import read_cues
    base = dict(position_x=0, position_y=0, scale_x=100, scale_y=100, rotation=0)
    place = lambda cue, at: shown(cue, 'original', base, at)['position_x']
    whole = next(cue for cue in read_cues(page.project) if cue.id == 'two')
    want = place(whole, 4200)
    if how == 'split':
        from twobyteasr.timeline.studio_commands import split_cue_command
        page.undo_stack.push(split_cue_command(page.project, 'two', 4000, 'second', 'words', None))
        at = 4200
    else:
        key(page, 'ripple_start', 4000)         # everything before 4.0 s goes
        at = 200
    rest = next(cue for cue in read_cues(page.project) if cue.start_ms <= at < cue.end_ms)
    assert abs(place(rest, at) - want) < .5
    saves(page)


def test_a_box_that_was_only_touched_writes_nothing(page):
    from twobyteasr.studio import video_property_keys as keys
    track, clip = page.project.video_tracks[0], page.project.video_tracks[0].clips[0]
    select(page, track, clip)
    pump(.3)
    page._seek(2.0)
    pump(.3)
    keys.toggle_keys(page, ('scale_x', 'scale_y'), '缩放')
    page._seek(8.0)
    pump(.3)
    page.video_scale_x.setValue(150)
    page.video_scale_x.editingFinished.emit()
    pump(.4)
    page.video_rotation.setFocus()              # the numbers stand still while one of them has the keyboard
    assert page.video_rotation.hasFocus()
    steps = page.undo_stack.index()
    page._seek(4.0)
    pump(.3)
    page.video_rotation.editingFinished.emit()  # as on leaving the box
    pump(.4)
    assert page.undo_stack.index() == steps


@pytest.fixture
def reading(page, monkeypatch):
    """「从画面取色」 pressed; its answer comes when the test says so."""
    from threading import Event
    from twobyteasr.studio import canvas_background_ui as ui
    go = Event()
    layers = [dict(source_path=__file__, source_ms=0)]
    monkeypatch.setattr(ui.puppet_layer, 'backdrop_picture', lambda picture, effects: picture)
    monkeypatch.setattr(ui.background, 'colors_from', lambda picture: go.wait(20) and ['#112233', '#445566', '#778899'])
    from twobyteasr.media import smart_object_mask
    import numpy
    from types import SimpleNamespace
    monkeypatch.setattr(smart_object_mask, 'VideoFrames', lambda *a, **k: SimpleNamespace(
        at=lambda stamp: SimpleNamespace(rgb=numpy.zeros((4, 4, 3), dtype='uint8'))))
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    page.undo_stack.push(SetCueFieldsCommand(page.project, 'three', {'text': 'typed'}, 'typed'))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(page, '_multitrack_preview_layers', lambda at: layers)
        page.canvas_background.sample_colors()
    assert not page.canvas_background.sample.isEnabled()
    return go


def test_undo_takes_back_what_is_still_being_prepared(page, reading):
    steps = page.undo_stack.index()
    page._undo_interactive()
    reading.set()
    pump(.6)
    typed = next(cue.text for cue in page.project.cues if cue.id == 'three')
    assert (page.undo_stack.index(), typed) == (steps, 'typed') and not page.project.render_settings.get('canvas_background')
    page._undo_interactive()
    assert page.undo_stack.index() == steps - 1 and page.undo_stack.canRedo()


def test_colours_of_another_film_are_dropped(page, reading):
    steps = page.undo_stack.index()
    page.canvas_background._token = (object(), page.canvas_background._token[1])
    token = page.canvas_background._token
    reading.set()
    page.canvas_background._picked(token, ['#112233', '#445566', '#778899'])
    pump(.3)
    assert page.undo_stack.index() == steps


def test_an_open_list_keeps_its_keys(page):
    """Windows sends the keys of an open menu to the main window; the shortcuts took them there first."""
    import ctypes
    from ctypes import wintypes
    from PySide6.QtWidgets import QMenu
    from twobyteasr.studio.studio_shortcuts import _StudioNativeKeyFilter
    message = wintypes.MSG(hWnd=int(page.window().winId()), message=0x0100, wParam=0x20)          # Space pressed
    pressed = lambda: _StudioNativeKeyFilter(page).nativeEventFilter(b'windows_generic_MSG', ctypes.addressof(message))[0]
    page.timeline.setFocus()
    menu = QMenu(page)
    menu.addAction('one')
    menu.popup(page.mapToGlobal(page.rect().center()))
    QApplication.processEvents()
    assert QApplication.activePopupWidget() is menu and not pressed()
    menu.close()
    QApplication.processEvents()
    assert pressed()


@pytest.mark.parametrize('kind', ['linear', 'smooth', 'hold'])
@pytest.mark.parametrize('a, b', [(0, 3500), (2500, 3500), (1000, 9000), (3000, 6000), (4000, 4500), (6500, 7000), (100, 900), (2000, 3000)])
def test_the_loudness_of_every_moment_outlives_a_cut(kind, a, b):
    from twobyteasr.timeline.audio_keyframes import GainCurve, without
    whole = GainCurve.from_rows([[2000, 0.0, kind], [3000, -20.0, kind], [6000, -20.0, kind], [7000, -3.0, kind]])
    rest = without(whole, a, b)
    for moment in range(0, 9000, 7):
        if not a - 1 <= moment < b:
            now = moment if moment < a else moment - (b - a)
            assert abs(rest.at(now) - whole.at(moment)) < .35, (moment, whole.at(moment), rest.at(now))


@pytest.mark.parametrize('kind', ['linear', 'smooth', 'hold'])
@pytest.mark.parametrize('at', [500, 2500, 3000, 6500, 8000])
def test_the_loudness_outlives_a_hold_and_another_speed(kind, at):
    from twobyteasr.timeline.audio_keyframes import GainCurve, opened, retimed
    from twobyteasr.timeline.clip_speed import Moved
    whole = GainCurve.from_rows([[2000, 0.0, kind], [3000, -20.0, kind], [6000, -20.0, kind], [7000, -3.0, kind]])
    held = opened(whole, at, 1500)
    moved = Moved(at, at + 2000, at + 1000)
    faster = retimed(whole, moved, moved.start, moved.end)
    for moment in range(5, 11_000, 10):             # beside the points: a jump there may be a millisecond off
        assert abs(held.at(moment if moment <= at else moment + 1500) - whole.at(moment)) < .35
        assert abs(faster.at(moved(moment)) - whole.at(moment)) < .6, (moment, moved(moment))
    assert held.at(at + 700) == whole.at(at)


@pytest.mark.parametrize('music_too', [False, True])
def test_a_curve_goes_with_its_sound_and_ducking_with_the_voice(music_too):
    from types import SimpleNamespace
    from twobyteasr.timeline.audio_keyframes import KEY, curves_follow, without
    dip = [[5000, 0.0, 'linear'], [6000, -10.0, 'linear']]
    project = SimpleNamespace(studio_state={KEY: {'voice': dict(manual=dip), 'music': dict(manual=dip, duck=dip, duck_settings={'x': 1})}})
    curves_follow(project, lambda curve: without(curve, 1000, 3000), {'voice', 'music'} if music_too else {'voice'}, picture=True)
    early = [[3000, 0.0, 'linear'], [4000, -10.0, 'linear']]
    assert project.studio_state[KEY] == {'voice': dict(manual=early),
                                         'music': dict(manual=early if music_too else dip, duck=early, duck_settings={'x': 1})}


# F33 (files), F41, F42, F43: what is asked for while something is still on its way.
@pytest.fixture
def colours(page):
    from twobyteasr.studio.color_grading_ui import open_color_panel
    track, clip = page.project.video_tracks[0], page.project.video_tracks[0].clips[0]
    select(page, track, clip)
    page._seek(1.0)
    pump(.3)
    open_color_panel(page)
    pump(.5)
    panel = page._color_panel
    assert panel.identity[-1] == clip.id
    return panel


def exposures(page):
    return [((clip.effects or {}).get('colorGradeV1') or {}).get('exposure', 0) for clip in page.project.video_tracks[0].clips]


def test_a_colour_just_turned_is_what_undo_takes_back(page, colours):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    page.undo_stack.push(SetCueFieldsCommand(page.project, 'three', {'text': 'typed'}, 'typed'))
    colours.set_parameter('exposure', .5)
    page._undo_interactive()
    typed = next(cue.text for cue in page.project.cues if cue.id == 'three')
    assert typed == 'typed' and not any(exposures(page))
    page._redo_interactive()
    assert .5 in exposures(page)


def test_a_colour_just_turned_is_saved(page, colours):
    from twobyteasr.projects.studio_project import load_project
    colours.set_parameter('exposure', .5)
    done = []
    page.save(on_finished=lambda path, error: done.append((path, error)))
    assert pump(40, lambda: done) and done[0][1] is None, done
    assert .5 in exposures(SimpleNamespace(project=load_project(done[0][0])))


def test_a_colour_just_turned_outlives_a_cut(page, colours):
    page._seek(1.0)
    pump(.3)
    colours.set_parameter('exposure', .5)
    page.timeline.setFocus()
    assert page._dispatch_shortcut_key('Q')
    pump(.6)
    assert .5 in exposures(page)


def test_the_style_panel_shows_what_undo_brought_back(page):
    page.select_cue('two')
    pump(.4)
    box, steps = page.style_font_size, page.undo_stack.index()
    before = box.value()
    box.setValue(before + 12)
    box.editingFinished.emit()
    assert pump(5, lambda: page.undo_stack.index() == steps + 1)
    pump(.5)
    page._undo_interactive()
    pump(.5)
    assert page.style_font_size.value() == before


def test_a_number_being_typed_is_taken_and_saved(page):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    track, clip = page.project.video_tracks[0], page.project.video_tracks[0].clips[0]
    select(page, track, clip)
    pump(.4)
    saved = []
    page.save, real = lambda **k: saved.append(page.project.video_tracks[0].clips[0].transform.rotation), page.save
    box = page.video_rotation
    box.setFocus()
    assert QApplication.focusWidget() is box
    box.lineEdit().setText('15')
    box.interpretText()
    press = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    QApplication.sendEvent(box, press)
    pump(.4)
    assert saved == [15]
    assert QApplication.focusWidget() is box
    page.save = real


def _typed_in_the_list(page):
    from twobyteasr.studio.cue_list_inline_edit import begin_list_inline_edit
    assert begin_list_inline_edit(page, 'one', 'original')
    return page._list_inline_editor.fields['original']


def _typed_on_the_timeline(page):
    cue = next(cue for cue in page.project.cues if cue.id == 'one')
    page.timeline._open_inline_editor(cue, False, cue.text)
    return page.timeline._inline_editor


@pytest.mark.parametrize('opened_box', [_typed_in_the_list, _typed_on_the_timeline])
def test_a_text_being_typed_is_taken_and_saved(page, opened_box):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    box = opened_box(page)
    pump(.2)
    box.setFocus()
    assert QApplication.focusWidget() is box
    box.selectAll()
    QTest.keyClicks(box, 'typed just now')
    path = Path(page.session.project_path)
    before = path.read_bytes()
    QTest.keyClick(box, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert pump(20, lambda: path.read_bytes() != before), 'nothing was saved'
    assert next(cue for cue in page.project.cues if cue.id == 'one').text == 'typed just now'
    from twobyteasr.projects.studio_project import load_project
    assert pump(20, lambda: load_project(path).cues[0].text == 'typed just now')


def test_undo_takes_back_files_that_are_still_being_read(page, tmp_path, monkeypatch):
    from concurrent.futures import Future
    from twobyteasr.studio import timeline_file_drop as drops
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    page.undo_stack.push(SetCueFieldsCommand(page.project, 'three', {'text': 'typed'}, 'typed'))
    steps, probed = page.undo_stack.index(), Future()
    monkeypatch.setattr(drops, 'probe', lambda path, project_id: probed)
    real = drops.probed_result
    seen = []
    monkeypatch.setattr(drops, 'probed_result', lambda future: seen.append(future) or real(future))
    drops.commit(page, [tmp_path / 'late.png'], 0)
    page._undo_interactive()
    probed.set_result(None)
    pump(.4)
    typed = next(cue.text for cue in page.project.cues if cue.id == 'three')
    assert typed == 'typed' and page.undo_stack.index() == steps and not seen
    page._undo_interactive()
    assert page.undo_stack.index() == steps - 1 and page.undo_stack.canRedo()


# ---- what is gone is not selected any more (F14, C-02)
def test_captions_that_were_merged_away_are_not_selected(page):
    page.cue_controller.apply_selection_scope(SelectionScope.explicit(['one', 'two', 'three'], 'one'))
    page.cue_controller.merge_with_next('one')
    pump(.3)
    present = {cue.id for cue in page.project.cues}
    assert len(present) == 2 and page.timeline.selected_ids <= present
    page.undo_stack.undo()
    pump(.3)
    assert page.timeline.selected_ids <= {cue.id for cue in page.project.cues}


@pytest.mark.parametrize('way', ['track', 'clip'])
def test_sound_that_was_deleted_with_its_picture_is_not_selected(tmp_path, monkeypatch, way):
    from tests.layer_parity import write_movie
    from tests.test_writer_matches_editor import TALK, spoken
    from twobyteasr.projects.studio_project import SubtitleProject, save_project
    from twobyteasr.timeline.studio_track_delete import delete_clips, delete_track
    needs_writer()
    data = spoken(write_movie(tmp_path/'film.mkv', frames=350), TALK, count=1)
    with opened(save_project(SubtitleProject.from_dict(data), tmp_path/'p.2byteproj'), monkeypatch) as page:
        track, sounds = page.project.video_tracks[0], page.project.audio_tracks
        clip = track.clips[0]
        select(page, track, clip)
        page.timeline.selected_audio_clip_ids = {sounds[0].clips[0].id}
        if way == 'track':
            delete_track(page, 'video', track.id)
        else:
            delete_clips(page, track.id, [clip.id])
        pump(.3)
        assert not [clip for track in page.project.audio_tracks for clip in track.clips]
        assert not page.timeline.selected_audio_clip_ids and not page.timeline.selected_segment_ids
        assert not page.timeline.selected_video_clip_id


def test_the_sound_lane_of_a_silent_film_is_cut_with_its_picture(tmp_path, monkeypatch):
    # The lane was made before anybody looked at the film; it stayed as long as the film, twice after one cut.
    from tests.studio_layers import studio
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms
    with studio(tmp_path, monkeypatch) as page:
        project = page.project
        project.media_pool[0].audio_metadata['has_audio'] = False
        assert [len(track.clips) for track in project.audio_tracks] == [1]
        page.undo_stack.push(ripple_ranges_command(project, [(500, 900)], page=page))
        spans = [[(c.source_in_ms, c.timeline_in_ms, c.timeline_out_ms) for t in tracks for c in t.clips]
                 for tracks in (project.video_tracks, project.audio_tracks)]
        assert spans[0] == spans[1] == [(0, 0, 500), (900, 500, 600)]
        assert timeline_duration_ms(project) == 600
        page.undo_stack.undo()
        assert timeline_duration_ms(project) == 1000 and len(project.audio_tracks[0].clips) == 1


# ---- found on 2026-12-25 in the second half of the night (F47 to F54)
@pytest.mark.parametrize('typed, kept', [(-10., -10.), (370., 10.), (-370., -10.), (350., 350.), (-360., 0.)])
def test_a_clip_turned_to_the_left_keeps_its_sign(typed, kept):
    """Written as 350, -10 went back to 0 the long way round, with the picture upside down in the middle (F53)."""
    from twobyteasr.projects.studio_project import VideoTransform
    turned = VideoTransform(rotation=typed)
    turned.validate()
    assert turned.rotation == kept and str(turned.rotation) == str(kept)


def test_the_number_that_is_there_typed_again_keeps_the_other_side(page):
    track, clip = page.project.video_tracks[0], page.project.video_tracks[0].clips[0]
    select(page, track, clip)
    page.video_scale_link.setChecked(False)
    page.video_scale_x.setValue(150)
    page.video_scale_x.editingFinished.emit()
    pump(.3)
    page.video_scale_link.setChecked(True)

    def scale():
        shape = page.project.video_tracks[0].clips[0].transform
        return round(shape.scale_x, 4), round(shape.scale_y, 4)
    assert scale() == (1.5, 1.)
    steps = page.undo_stack.index()
    for number in (1, 15, 150):             # the three keys
        page.video_scale_x.setValue(number)
    page.video_scale_x.editingFinished.emit()
    pump(.3)
    assert scale() == (1.5, 1.) and page.undo_stack.index() == steps
    for number in (7, 75):
        page.video_scale_x.setValue(number)
    page.video_scale_x.editingFinished.emit()
    pump(.3)
    assert scale() == (.75, .5)


def test_the_keyed_numbers_are_there_again_after_a_look_at_another_clip(page):
    from twobyteasr.studio import video_property_keys as keys
    key(page, 'split', 5000)
    track = page.project.video_tracks[0]
    first, second = track.clips[:2]
    select(page, track, first)
    page._seek(1.0)
    pump(.3)
    keys.toggle_keys(page, ('position_x', 'position_y'), '位置')
    page.video_position_x.setValue(30)
    page.video_position_x.editingFinished.emit()
    pump(.4)
    shown = page.video_position_x.value()
    assert shown == 30
    for at, number in ((7.0, 1), (2.0, 0)):
        page._seek(at)
        track = page.project.video_tracks[0]
        select(page, track, track.clips[number])
        pump(.3)
    assert page.video_position_x.value() == shown


def test_leaving_a_keyframe_box_while_the_film_plays_writes_nothing(page):
    from twobyteasr.studio import video_property_keys as keys
    from twobyteasr.studio.video_keyframe_editor import MOTION
    track, clip = page.project.video_tracks[0], page.project.video_tracks[0].clips[0]
    select(page, track, clip)
    for at, turn in ((1.0, 0), (5.0, 40)):
        page._seek(at)
        pump(.3)
        if not turn:
            keys.toggle_keys(page, ('rotation',), '旋转')
        else:
            page.video_rotation.setValue(turn)
            page.video_rotation.editingFinished.emit()
        pump(.3)
    page._seek(1.0)
    pump(.3)
    panel = page.keyframe_page
    panel.refresh()
    panel.selector.setCurrentIndex(next(i for i, row in enumerate(panel.rows) if row.field and row.field.key == 'rotation'))

    def points():
        return [row[:2] for row in page.project.video_tracks[0].clips[0].effects[MOTION]['rotation']]
    before = points()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(type(page.video), 'playback_intended', True, raising=False)
        page.timeline.playhead_ms = 3000        # the film goes on; the box keeps what it showed
        panel.refresh()
        panel.edit_value()
        assert points() == before
        panel.value.setValue(12)                # typed: the moment the person saw it at
        panel.edit_value()
    assert points() == [[1000, 12.], [5000, 40.]]


def _files(monkeypatch, tmp_path, names):
    """The reading of dropped files, answered when the test says so: ``{name: Event}``."""
    from threading import Event
    from twobyteasr.media.media_ingest import MediaIngestResult
    from twobyteasr.studio import studio_media_flow as flow
    gates = {name: Event() for name in names}

    def read(path, *, generation, project_token, **_):
        assert gates[path.name if hasattr(path, 'name') else str(path).rsplit('/', 1)[-1]].wait(20)
        return MediaIngestResult(generation=generation, project_token=project_token, source_path=str(path), duration_ms=1000,
                                 has_video=False, has_audio=True, sample_rate=48_000, channels=2, fps=0.,
                                 fingerprint='fp-' + str(path)[-9:])
    monkeypatch.setattr(flow, 'ingest_media', read)
    return gates, [(tmp_path / name).as_posix() for name in names]


def _sounds(page):
    names = {asset.asset_id: asset.display_name for asset in page.project.media_pool}
    return sorted((names[clip.asset_id], clip.timeline_in_ms) for track in page.project.audio_tracks for clip in track.clips
                  if names[clip.asset_id].endswith('.mp3'))


def test_files_let_go_one_after_another_all_arrive(page, tmp_path, monkeypatch):
    gates, paths = _files(monkeypatch, tmp_path, ['one.mp3', 'two.mp3', 'six.mp3'])
    for number, path in enumerate(paths):
        page._begin_media_drop([path], 1000 * number)
    for gate in reversed(gates.values()):
        gate.set()
    pump(8, lambda: len(_sounds(page)) == 3)
    assert _sounds(page) == [('one.mp3', 0), ('six.mp3', 2000), ('two.mp3', 1000)], 'each once, where it was let go'
    assert page.undo_stack.index() == 3
    saves(page)


def test_undo_drops_the_file_beside_the_timeline_that_is_still_being_read(page, tmp_path, monkeypatch):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    page.undo_stack.push(SetCueFieldsCommand(page.project, 'three', {'text': 'typed'}, 'typed'))
    gates, paths = _files(monkeypatch, tmp_path, ['one.mp3', 'two.mp3'])
    for path in paths:
        page._begin_media_drop([path], 0)
    page._undo_interactive()                    # the second one
    gates['one.mp3'].set()
    pump(8, lambda: _sounds(page))
    pump(.3)
    assert _sounds(page) == [('one.mp3', 0)] and page.undo_stack.index() == 2
    page._begin_media_drop(paths[1:], 0)
    page._undo_interactive()                    # the only one being read
    gates['two.mp3'].set()
    pump(.5)
    assert _sounds(page) == [('one.mp3', 0)] and page.undo_stack.index() == 2
    page._undo_interactive()
    page._undo_interactive()
    assert page.undo_stack.index() == 0 and page.undo_stack.canRedo()


def test_undo_during_a_drag_drops_the_drag(page):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    page.undo_stack.push(SetCueFieldsCommand(page.project, 'three', {'text': 'typed'}, 'typed'))
    timeline = page.timeline
    place = timeline._active_cue_rect('two').center().toPoint()
    QTest.mousePress(timeline, Qt.LeftButton, pos=place)
    for step in range(1, 6):
        QTest.mouseMove(timeline, place + QPoint(12 * step, 0))
        QApplication.processEvents()
    page._undo_interactive()
    QTest.mouseRelease(timeline, Qt.LeftButton, pos=place + QPoint(60, 0))
    pump(.4)
    where = {cue.id: (cue.start_ms, cue.text) for cue in page.project.cues}
    assert where['two'][0] == 3000 and where['three'][1] == 'typed' and page.undo_stack.index() == 1
    page._undo_interactive()
    assert page.undo_stack.index() == 0 and page.undo_stack.canRedo()


@pytest.mark.parametrize('what', ['caption', 'clip'])
def test_what_is_deleted_during_a_drag_is_not_moved_afterwards(page, what, monkeypatch):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from twobyteasr.projects.document_read import read_cues
    failed = []
    monkeypatch.setattr(sys, 'excepthook', lambda kind, error, trace: failed.append(error))
    timeline = page.timeline
    track = page.project.video_tracks[0]
    if what == 'clip':
        key(page, 'split', 5000)
        timeline.set_visible_window(0, 12_000)
        track = page.project.video_tracks[0]
        gone = track.clips[-1].id
        place = timeline._media_clip_rect('video', track.id, gone).center().toPoint()
    else:
        gone, place = 'two', timeline._active_cue_rect('two').center().toPoint()
    QTest.mousePress(timeline, Qt.LeftButton, pos=place)
    for step in range(1, 6):
        QTest.mouseMove(timeline, place + QPoint(12 * step, 0))
        QApplication.processEvents()
    assert timeline._clip_drag if what == 'clip' else timeline._timing_preview
    page._delete_current()
    QApplication.processEvents()
    steps = page.undo_stack.index()
    there = {cue.id for cue in read_cues(page.project)} | {clip.id for clip in page.project.video_tracks[0].clips}
    QTest.mouseRelease(timeline, Qt.LeftButton, pos=place + QPoint(60, 0))
    pump(.4)
    assert gone not in there and not failed and page.undo_stack.index() == steps
    assert not timeline._drag and not timeline._clip_drag and not timeline._timing_preview
    page._undo_interactive()
    pump(.2)
    assert gone in {cue.id for cue in read_cues(page.project)} | {clip.id for clip in page.project.video_tracks[0].clips}
    saves(page)


def test_a_place_set_by_hand_outlives_the_tracking_that_was_running(page, monkeypatch):
    from threading import Event
    from types import SimpleNamespace
    from twobyteasr.media import redaction_tracker
    from twobyteasr.media import redaction as R
    track, clip = page.project.video_tracks[0], page.project.video_tracks[0].clips[0]
    select(page, track, clip)
    control, go = page._redaction, Event()
    box = R.normalize_redaction(dict(id='box', kind='solid', start_ms=0, end_ms=8000,
                                     keyframes=[dict(t=0, x=.1, y=.1, w=.2, h=.2)]))
    control._write('打码', [box])
    monkeypatch.setattr(redaction_tracker, 'opencv_available', lambda: True)
    monkeypatch.setattr(redaction_tracker, 'track_box', lambda *a, **k: go.wait(20) and SimpleNamespace(
        status='done', message='', end_ms=4000, keyframes=[dict(t=t, x=.5, y=.5, w=.2, h=.2) for t in (0, 2000, 4000)]))
    monkeypatch.setattr(control, 'selected_box', lambda: next(iter(control.boxes(control.target()[1])), None))
    control.toggle_tracking()
    moved = R.normalize_redaction(dict(box, keyframes=[dict(t=0, x=.7, y=.7, w=.2, h=.2)]))
    control._replace('移动打码框', moved)
    go.set()
    pump(1.5, lambda: control._tracking is None)
    now = control.boxes(control.target()[1])
    assert [frame['x'] for frame in now[0]['keyframes']] == [.7]


# --- a jump over a stretch that was recognised again ---------------------------------------------------------------

@pytest.mark.parametrize('first', (('ripple_start', 5000), ('split', 5000)), ids=('cut', 'split'))
def test_a_jump_over_a_recognised_stretch_and_a_cut_goes_through_at_once(tmp_path, first):
    """In a project that was opened with both: the stretch lent the captions out, and the cut found none."""
    from tests.test_writer_matches_editor import film
    from tests.writer_desk import Desk, needs_writer, same
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.recognition import range_recognition as ranges
    from twobyteasr.timeline.range_replace import ReplaceRangeCuesCommand
    needs_writer()
    desk = Desk(film('movie.mp4', 'plain'), tmp_path/'film.2byteproj', rust=True)
    try:
        start = desk.meaning()
        desk.key(*first)
        middle, cut = desk.head, desk.meaning()
        row = dict(start_ms=100, end_ms=900, text='again', words=[dict(text='again', start_ms=100, end_ms=900)])

        def again(project):
            cue = StudioCue('again', 1540, 2340, 'again', project.cues[0].speaker_id, evidence_refs=['range:1'])
            plan = ranges.splice_range(project, (1440, 2940), ranges.RangePayload(1440, 2940, cues=[cue], evidence={'range:1': row}),
                                       foreign_speakers=False, borrow_unchanged=True)
            return ReplaceRangeCuesCommand(project, plan, dict(window_ms=[1440, 2940], result_key=plan.result_key), None)
        desk.push(again)
        last, done = desk.head, desk.meaning()
        assert done != cut
        desk.save()
        desk.reopen()

        def noted():
            from twobyteasr.projects.document_read import read_value
            return read_value(desk.project, 'generation_metadata', 'range_recognitions')
        for target, want in (('root', start), (last, done), ('root', start), (middle, cut), (last, done)):
            desk.stack.checkout(target)
            same(want, desk.meaning(), target)
            same(desk.writer(), desk.meaning(), target)
            assert bool(noted()) is (target == last), 'the note of the recognition goes and comes with its captions'
        desk.save()
    finally:
        desk.close()


def test_a_look_at_the_film_that_was_replaced_meanwhile_says_nothing_of_the_new_one(page, tmp_path):
    """The look at a film on a slow disk ends after the user linked the project to another file."""
    from tests.layer_parity import write_movie
    from twobyteasr.studio.studio_helpers import probe_media_identity
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import relink_media_asset
    old_path = page.project.media.path
    old, other = probe_media_identity(old_path), write_movie(tmp_path/'longer.mkv', frames=400)
    new = probe_media_identity(str(other))
    asset = page.project.media_pool[0].asset_id
    page.undo_stack.push(media_graph_command(page.project, 'relinked', lambda work: relink_media_asset(
        work, asset, str(other), fingerprint=new['fingerprint'], identity=new)))
    steps, media = page.undo_stack.count(), page.project.media
    before = media.path, media.duration_ms, media.fingerprint
    page._project_media_probe_ready(page._project_probe_generation, str(page.project_path),
                                    dict(source=old_path, identity=dict(old), elapsed_ms=1))
    media = page.project.media
    assert (media.path, media.duration_ms, media.fingerprint) == before and page.undo_stack.count() == steps


# --- the card of a caption that was just made, or is gone (F55, F56, F57 of the acceptance runs) -------------------

@pytest.mark.parametrize('translated', (False, True))
def test_words_typed_into_a_new_caption_are_its_own_and_are_saved(page, translated):
    """T, E, type, click elsewhere, Ctrl+S: the most ordinary order there is."""
    from tests.test_everyday_actions import Visit, on_disk, typed
    from twobyteasr.projects.document_read import read_cues, read_value
    visit = Visit(page)
    if translated:
        for cue in ('one', 'two', 'three'):
            page.cue_controller.set_translation(cue, f'translated {cue}')
        page.timeline.set_subtitle_layer('original')
    before, steps = visit.agree('before'), page.undo_stack.count()
    for at, words in ((1500, 'words between'), (8500, 'last words')):
        page._seek(at/1000)
        pump(.2)
        page._add_subtitle_at_playhead()
        pump(.4)
        page._edit_subtitle_at_playhead()
        page.subtitle_edit_input.setPlainText(words)
        page._commit_canvas_inline_edit()
        pump(.3)
        assert words in [cue.text for cue in read_cues(page.project)]
        assert words not in (read_value(page.project, 'generation_metadata', 'translations') or {}).values()
        visit.save(words)
    after = visit.agree('typed')
    assert on_disk(page.session.project_path) == after
    new = next(cue for cue in read_cues(page.project) if cue.text == 'last words')
    typed(page, 'typed once more', new.id)
    key(page, 'ripple_start', 1000)
    visit.save('cut')
    while page.undo_stack.index() > steps:
        page.undo_stack.undo()
    assert visit.agree('undone') == before
    while page.undo_stack.canRedo():
        page.undo_stack.redo()
    visit.save('done again')


@pytest.mark.parametrize('gone', ('undone', 'deleted', 'typed into'))
def test_the_card_of_a_caption_that_is_gone_holds_no_save_back(page, gone):
    """The save asks the open card first. A card nobody typed into has nothing to hand in."""
    from tests.test_everyday_actions import typed
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.timeline.studio_commands import delete_cues_command
    page._seek(1.5)
    pump(.2)
    page._add_subtitle_at_playhead()
    pump(.4)
    new = next(cue.id for cue in read_cues(page.project) if cue.id not in ('one', 'two', 'three'))
    if gone == 'typed into':
        page.subtitle_edit_input.setPlainText('not lost')
    if gone == 'undone':
        page.undo_stack.undo()
    else:
        page.undo_stack.push(delete_cues_command(page.project, [new]))
    pump(.3)
    typed(page, 'something else to save', 'two')
    done = []
    page.project_controller.save(on_finished=lambda path, error: done.append(error))
    if gone == 'typed into':                            # these words are only in the card: it says so and keeps them
        pump(2)
        assert page.subtitle_edit_input.toPlainText() == 'not lost'
        page._cancel_canvas_inline_edit()
        return
    assert pump(20, lambda: done) and done[0] is None
    assert page.undo_stack.isClean()


@pytest.mark.parametrize('gone', [True, False])
def test_a_film_whose_length_nobody_could_read_opens_and_gets_it_later(tmp_path, monkeypatch, gone):
    # The recording was moved away or damaged when the project was made: its piece has no length. The writer refused the project.
    from tests.studio_layers import SIZE, opened, save_page, write_movie
    from tests.test_w2e_object_mask_and_tracking import await_gui
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project
    from twobyteasr.projects.studio_project_controller import save_project
    movie = write_movie(tmp_path/'film.mkv')
    mark = GLOBAL_MEDIA_SERVICE.metadata(str(movie)).to_dict()['fingerprint']
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 0, mark, width=SIZE[0], height=SIZE[1]), cues=[])
    project.validate()
    project.cues = [StudioCue('cue', 0, 900, '还在')]
    path = save_project(project, tmp_path/'unread.2byteproj')
    piece = load_project(path).video_tracks[0].clips[0]
    assert (piece.source_out_ms, piece.timeline_out_ms) == (0, 0)
    if gone:
        movie.rename(tmp_path/'elsewhere.mkv')
    with opened(path, monkeypatch) as page:
        if gone:
            assert page.cue_controller.set_text('cue', '改过') and page.undo_stack.count() == 1
            page.undo_stack.undo()
            assert page.project.cues[0].text == '还在'
            page.undo_stack.redo()
            assert load_project(save_page(page, tmp_path/'again.2byteproj')).cues[0].text == '改过'
            return
        await_gui(lambda: page.project.media.duration_ms > 0, lambda: page.save_state.text(), seconds=20)
        clip = page.project.video_tracks[0].clips[0]
        assert (clip.timeline_in_ms, clip.timeline_out_ms, page.project.media.duration_ms) == (0, 1000, 1000)
        key(page, 'ripple_start', 400)
        assert max(clip.timeline_out_ms for clip in page.project.video_tracks[0].clips) == 600
        while page.undo_stack.canUndo():
            page.undo_stack.undo()
        while page.undo_stack.canRedo():
            page.undo_stack.redo()
        assert max(clip.timeline_out_ms for clip in page.project.video_tracks[0].clips) == 600
        save_page(page, tmp_path/'again.2byteproj')
