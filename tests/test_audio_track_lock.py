"""A sound track can be locked like a picture track (2026-12-23, user: 「還有讓音頻軌道也能鎖定吧」)."""
import copy
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.playback.audio_graph import capture_audio_graph
from twobyteasr.projects.studio_project import AudioTrack, StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_project_controller import load_project, save_project
from twobyteasr.studio.studio_media_drop import MediaDropCommand, PlacedMediaDropCommand
from twobyteasr.studio.studio_track_header import ACTIONS, action_at, button_rect
from twobyteasr.timeline import audio_clip_trim, cut_ripple, media_clipboard, nested_sequences
from twobyteasr.timeline.audio_keyframes import Keyframe, edit_keyframe_command
from twobyteasr.timeline.clip_gain import clip_gains_command
from twobyteasr.timeline.clip_speed import clip_speed_command
from twobyteasr.timeline.frame_hold import hold_from
from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection, resolve_insert_targets
from twobyteasr.timeline.studio_clip_edit import (_finalize_edit, _working_copy, clip_edit_command, reassign_clips_command,
                                                  ripple_ranges_command, split_audio_command)
from twobyteasr.timeline.studio_media_commands import TrackStateCommand, media_graph_command
from twobyteasr.timeline.studio_media_pool import (add_audio_clip, add_media_asset, add_video_clip, can_detach_clip_audio,
                                                   detach_clip_audio, free_sound_lane, linked_sound_locked, move_video_clip,
                                                   placement_plan, remove_video_clip, set_clip_effect_keys,
                                                   set_video_clip_audio_enabled, set_video_clip_enabled, set_video_track_state,
                                                   trim_video_clip, trim_video_clip_edges)
from twobyteasr.timeline.studio_selection import (ClipSelection, copy_selection_command, delete_selection_command,
                                                  move_selection_command)
from twobyteasr.timeline.studio_track_delete import DeleteTrackCommand
from twobyteasr.timeline.studio_track_gain import (audio_track_locked, gain_command, linked_video_track, lock_words,
                                                   toggle_lock_command)
from twobyteasr.timeline.studio_transitions import set_transition

from .test_ai_cut import media as ai_media  # noqa: F401  (a fixture)
from .test_ai_cut import _project as ai_project
from .test_ai_cut_update import Desk, film_sheet

APP = QApplication.instance() or QApplication([])


@pytest.fixture
def project(tmp_path):
    """V1/A1 the recording (0–10 s), V2/A2 a film with sound (2–6 s), A3 music in two pieces (0–3 and 5–8 s)."""
    for name in ('main.mp4', 'game.mp4', 'music.wav'):
        (tmp_path / name).write_bytes(b'not decoded here')
    p = SubtitleProject(StudioMedia(str(tmp_path / 'main.mp4'), duration_ms=10_000, width=64, height=48),
                        cues=[StudioCue('cue', 500, 1500, '字幕')])
    p.validate()
    p.media_pool[0].audio_metadata['has_audio'] = True
    film = add_media_asset(p, tmp_path / 'game.mp4', duration_ms=8000, audio_metadata={'has_audio': True},
                           video_metadata={'has_video': True, 'width': 64, 'height': 48}, materialize_audio=False)
    music = add_media_asset(p, tmp_path / 'music.wav', duration_ms=9000, audio_metadata={'has_audio': True},
                            materialize_audio=False)
    p.validate()
    for asset in p.media_pool:
        asset.offline = False
    SourceInsertCommand(p, SourceSelection(film.asset_id, 1000, 5000, 'av'), 2000).redo()
    SourceInsertCommand(p, SourceSelection(music.asset_id, 0, 3000, 'audio'), 0).redo()
    add_audio_clip(p, 'A3', music.asset_id, timeline_in_ms=5000, source_in_ms=3000, source_out_ms=6000)
    assert [t.id for t in p.video_tracks] == ['V1', 'V2'] and [t.id for t in p.audio_tracks] == ['A1', 'A2', 'A3']
    assert [len(t.clips) for t in p.audio_tracks] == [1, 1, 2]
    return p


def lane(p, name):
    return next(t for t in (*p.video_tracks, *p.audio_tracks) if t.id == name)


def state(p):
    return copy.deepcopy((p.video_tracks, p.audio_tracks, p.av_track_groups))


def lock(p, name):
    toggle_lock_command(p, name).redo()
    assert lane(p, name).locked


def refused(p, make):
    """The edit is refused, and nothing at all has changed; what it says."""
    before = state(p)
    with pytest.raises(ValueError) as error:
        command = make(p)
        if command is not None:
            command.redo()
    assert state(p) == before
    assert '锁' in str(error.value) or 'locked' in str(error.value)
    return str(error.value)


def fade(p, name, clip_id):
    working = _working_copy(p)
    set_transition(working, 'audio', name, right_clip_id=clip_id, edge='in', duration_ms=300)
    return _finalize_edit(p, working, 'x')


# ---------------------------------------------------------------- the lock

def test_the_lock_is_one_undo_step_and_only_that_track(project):
    stack = QUndoStack()
    before = state(project)
    stack.push(toggle_lock_command(project, 'A3'))
    assert [t.id for t in (*project.video_tracks, *project.audio_tracks) if t.locked] == ['A3']
    assert audio_track_locked(project, 'A3') and stack.undoText() == '锁定音频轨'
    stack.undo()
    assert state(project) == before
    stack.redo()
    stack.push(toggle_lock_command(project, 'A3'))
    assert not lane(project, 'A3').locked and stack.undoText() == '解锁音频轨'


def test_save_and_reopen_keeps_it_and_an_old_file_opens_unlocked(project, tmp_path):
    lock(project, 'A3')
    lock(project, 'A2')
    path = save_project(project, tmp_path / 'locked.2byteproj')
    assert {t.id: t.locked for t in load_project(path).audio_tracks} == {'A1': False, 'A2': True, 'A3': True}
    assert not any(t.locked for t in load_project(path).video_tracks)
    assert AudioTrack(id='A9', name='A9').locked is False


def test_what_is_heard_does_not_change(project):
    before = capture_audio_graph(project)['segments']
    lock(project, 'A3')
    lock(project, 'A2')
    assert capture_audio_graph(project)['segments'] == before


def test_a_picture_lock_still_takes_its_sound_along(project):
    stack = QUndoStack()
    assert linked_video_track(project, 'A2').id == 'V2' and linked_video_track(project, 'A3') is None
    assert lock_words(project, 'A2')[1] == {'video': 'V2'} and lock_words(project, 'A3')[1] == {}
    stack.push(TrackStateCommand(project, '锁定视频轨', lambda p: set_video_track_state(p, 'V2', locked=True)))
    assert lane(project, 'A2').locked and audio_track_locked(project, 'A2') and not lane(project, 'A3').locked
    assert '一起锁定' in lock_words(project, 'A2')[0] and '上解锁' in lock_words(project, 'A2')[0]
    clip = lane(project, 'V2').clips[0]
    assert '视频轨 V2' in refused(project, lambda p: clip_edit_command(p, 'V2', 'move', clip_id=clip.id, start=3000))
    stack.push(TrackStateCommand(project, '解锁视频轨', lambda p: set_video_track_state(p, 'V2', locked=False)))
    assert not audio_track_locked(project, 'A2')


def test_an_old_project_whose_picture_alone_says_locked(project):
    lane(project, 'V2').locked = True           # written before the sound followed
    assert not lane(project, 'A2').locked and audio_track_locked(project, 'A2')


# ---------------------------------------------------------------- a sound track of its own

OWN = {
    'move': lambda p, c: move_selection_command(p, ClipSelection(audio_ids={c.id}), 3000),
    'group move': lambda p, c: move_selection_command(p, ClipSelection(audio_ids={c.id, lane(p, 'A2').clips[0].id}), 500),
    'trim': lambda p, c: audio_clip_trim.trim_command(p, {c.id: (0, 2000)}),
    'split': lambda p, c: split_audio_command(p, 'A3', c.id, 1000),
    'delete': lambda p, c: delete_selection_command(p, ClipSelection(audio_ids={c.id})),
    'delete alone': lambda p, c: delete_selection_command(p, ClipSelection(audio_ids={c.id}, alone=True)),
    'delete track': lambda p, c: DeleteTrackCommand(p, 'audio', 'A3'),
    'duplicate': lambda p, c: copy_selection_command(p, ClipSelection(audio_ids={c.id}), 8000),
    'gap': lambda p, c: clip_edit_command(p, 'A3', 'gap', start=3000, end=5000),
    'clip gain': lambda p, c: clip_gains_command(p, {('A3', c.id): -6.}),
    'track gain': lambda p, c: gain_command(p, 'A3', -6.),
    'volume keyframe': lambda p, c: edit_keyframe_command(p, 'A3', point=Keyframe(1000, -6.)),
    'fade': lambda p, c: fade(p, 'A3', c.id),
    'drop on it': lambda p, c: add_audio_clip(p, 'A3', c.asset_id, timeline_in_ms=9000),
    'cut list': lambda p, c: __import__('twobyteasr.studio.studio_autocut', fromlist=['x']).check_rough_cut(p, [(1000, 2000)]),
}


@pytest.mark.parametrize('edit', OWN)
def test_a_locked_sound_track_is_not_changed(project, edit):
    if edit not in ('cut list', 'gap'):     # one only checks, the other needs a hole in every track
        assert OWN[edit](copy.deepcopy(project), lane(project, 'A3').clips[0])         # it works while nothing is locked
    lock(project, 'A3')
    first = lane(project, 'A3').clips[0]
    kept, gains = copy.deepcopy(lane(project, 'A3')), copy.deepcopy(project.studio_state.get('audio_track_gain_db'))
    before = state(project)
    try:
        command = OWN[edit](project, first)
        if hasattr(command, 'redo'):
            command.redo()
    except ValueError as error:
        assert ('锁' in str(error) or 'locked' in str(error)) and state(project) == before
    else:                               # of several things the locked one stays out, as with a locked picture track
        assert edit in ('group move',)
    assert lane(project, 'A3') == kept and project.studio_state.get('audio_track_gain_db') == gains


def test_ripple_leaves_a_locked_sound_track_where_it_is(project):
    lock(project, 'A3')
    kept = copy.deepcopy(lane(project, 'A3').clips)
    stack = QUndoStack()
    before = state(project)
    stack.push(ripple_ranges_command(project, [(3000, 4000)]))
    assert lane(project, 'A3').clips == kept and max(c.timeline_out_ms for c in lane(project, 'V1').clips) == 9000
    stack.undo()
    assert state(project) == before
    assert any('A3' in line for line in cut_ripple.locked_after(project, 1000))         # the AI's cuts are refused


def test_new_sounds_go_beside_a_locked_track(project):
    music = lane(project, 'A3').clips[0].asset_id
    selection = SourceSelection(music, 0, 500, 'audio')
    assert free_sound_lane(project, 8500, 9000).id == 'A3'
    assert resolve_insert_targets(project, selection, 8500, pointer_audio='A3') == ('new', 'A3')
    copied = media_clipboard.capture(project, ClipSelection(audio_ids={lane(project, 'A3').clips[0].id}))
    lock(project, 'A3')
    assert free_sound_lane(project, 8500, 9000) is None
    assert resolve_insert_targets(project, selection, 8500, pointer_audio='A3') == ('new', 'new')
    assert placement_plan(project, music, 'audio', timeline_in_ms=8500, audio_track_id='A3')['new_audio_track']
    kept = copy.deepcopy(lane(project, 'A3'))
    try:
        media_clipboard.paste_command(project, copied, 8500, target='A3').redo()
    except ValueError:
        pass
    assert lane(project, 'A3') == kept


# ---------------------------------------------------------------- the sound of a picture, locked alone

def graph(mutate):
    return lambda p, c: media_graph_command(p, 'x', lambda working: mutate(working, c))


LINKED = {
    'move': lambda p, c: clip_edit_command(p, 'V2', 'move', clip_id=c.id, start=3000),
    'trim': lambda p, c: clip_edit_command(p, 'V2', 'trim', clip_id=c.id, start=2000, end=5000),
    'split': lambda p, c: clip_edit_command(p, 'V2', 'split', clip_id=c.id, time_ms=3000),
    'ripple': lambda p, c: clip_edit_command(p, 'V2', 'ripple_start', clip_id=c.id, time_ms=3000),
    'group move': lambda p, c: move_selection_command(p, ClipSelection(video_ids={c.id}), 1000),
    'delete': lambda p, c: delete_selection_command(p, ClipSelection(video_ids={c.id})),
    'delete sound alone': lambda p, c: delete_selection_command(p, ClipSelection(audio_ids={lane(p, 'A2').clips[0].id}, alone=True)),
    'delete picture alone': lambda p, c: delete_selection_command(p, ClipSelection(video_ids={c.id}, alone=True)),
    'delete track': lambda p, c: DeleteTrackCommand(p, 'video', 'V2'),
    'other track': lambda p, c: reassign_clips_command(p, 'V2', 'V1', [c.id], start=11_000),
    'speed': lambda p, c: clip_speed_command(p, 'V2', c.id, 2.),
    'freeze': lambda p, c: hold_from(p, 'V2', c.id, 3000),
    'nest': lambda p, c: nested_sequences.nest_command(p, [c.id], render=lambda *_: dict(path='nest.mkv', digest='d', fps=25., width=64, height=48))[0],
    'copy': lambda p, c: media_clipboard.capture(p, ClipSelection(video_ids={c.id})),
    'clip gain': lambda p, c: clip_gains_command(p, {('A2', lane(p, 'A2').clips[0].id): -6.}),
    'detach': graph(lambda w, c: detach_clip_audio(w, 'V2', c.id)),
    'sound off': graph(lambda w, c: set_video_clip_audio_enabled(w, 'V2', c.id, False)),
    'clip off': graph(lambda w, c: set_video_clip_enabled(w, 'V2', c.id, False)),
    'pool move': graph(lambda w, c: move_video_clip(w, 'V2', c.id, 3000)),
    'pool trim': graph(lambda w, c: trim_video_clip(w, 'V2', c.id, source_in_ms=0, source_out_ms=900)),
    'pool edges': graph(lambda w, c: trim_video_clip_edges(w, 'V2', c.id, timeline_out_ms=3000)),
    'pool remove': graph(lambda w, c: remove_video_clip(w, 'V2', c.id)),
    'add with sound': graph(lambda w, c: add_video_clip(w, 'V2', c.asset_id, timeline_in_ms=7000, source_out_ms=1000)),
}


@pytest.mark.parametrize('edit', LINKED)
def test_a_picture_does_not_leave_its_locked_sound(project, edit):
    if edit != 'freeze':                # that one reads a frame of the file
        LINKED[edit](copy.deepcopy(project), lane(project, 'V2').clips[0])     # it works while nothing is locked
    lock(project, 'A2')
    assert refused(project, lambda p: LINKED[edit](p, lane(p, 'V2').clips[0]))


def test_looks_of_the_picture_stay_free_while_its_sound_is_locked(project):
    lock(project, 'A2')
    clip = lane(project, 'V2').clips[0]
    sound = copy.deepcopy(lane(project, 'A2').clips)
    media_graph_command(project, 'x', lambda w: set_clip_effect_keys(w, 'V2', clip.id, {'redactions': []})).redo()
    assert lane(project, 'A2').clips == sound
    # A picture without sound may still come to the track; one with sound may not (see 'add with sound').
    silent = media_graph_command(project, 'x', lambda w: add_video_clip(
        w, 'V2', clip.asset_id, timeline_in_ms=7000, source_out_ms=1000, audio_enabled=False))
    silent.redo()
    assert len(lane(project, 'V2').clips) == 2 and lane(project, 'A2').clips == sound
    assert can_detach_clip_audio(project, 'V2', clip.id) and nested_sequences.refusal(project, [clip.id])
    assert linked_sound_locked(project, 'V2') and not linked_sound_locked(project, 'V1')


def media(path, **more):
    return SimpleNamespace(**{**dict(source_path=str(path), error='', duration_ms=1000, fingerprint='f', width=64, height=48, fps=25.,
                                     has_video=True, has_audio=True, source_start_ms=0, sample_rate=48000, channels=2,
                                     audio_streams=(), sample_timeline_origin_ms=0), **more})


@pytest.mark.parametrize('heard', [True, False])
def test_files_dropped_on_a_track_whose_sound_is_locked(project, tmp_path, heard):
    (tmp_path / 'new.mp4').write_bytes(b'x')
    result = media(tmp_path / 'new.mp4', has_audio=heard)
    lock(project, 'A2')
    sound = copy.deepcopy(lane(project, 'A2').clips)
    for make in (lambda: MediaDropCommand(project, [result], 7000, 'V2'),
                 lambda: PlacedMediaDropCommand(project, [result], 7000, track_id='V2', new_track_index=2)):
        command = make()
        command.redo()
        # With sound it goes on a new track, as beside a locked picture track; a silent one lands where it was dropped.
        assert len(project.video_tracks) == (3 if heard else 2) and len(lane(project, 'V2').clips) == (1 if heard else 2)
        assert lane(project, 'A2').clips == sound
        command.undo()


# ---------------------------------------------------------------- the AI's cut sheet

def test_the_cut_sheet_leaves_a_picture_with_locked_sound_alone(ai_media, tmp_path):  # noqa: F811
    from twobyteasr.system.platform_media import ffmpeg_tool
    if not ffmpeg_tool('ffprobe').is_file():
        pytest.skip('needs the bundled ffprobe to see that the film has sound')
    desk = Desk(*ai_project(ai_media, tmp_path))
    sheet = film_sheet(ai_media)
    desk.apply(sheet)
    clip = desk.clip('s01/picture/p1')
    home = desk.track_of(clip.id)
    sound = next(t for t in desk.project.audio_tracks if any(c.linked_video_clip_id == clip.id for c in t.clips))
    desk.stack.push(toggle_lock_command(desk.project, sound.id))
    picture, kept = copy.deepcopy(clip), copy.deepcopy(sound.clips)

    def sounds():
        return next(t for t in desk.project.audio_tracks if t.id == sound.id).clips

    other = copy.deepcopy(sheet)
    other['shots'][0]['picture'][0].update({'in': 3, 'audio': 'full'})
    other['shots'][0]['layers'][0]['text'] = '新标题'
    other['shots'][1]['picture'][0]['audio'] = 'full'            # a silent one there would get a sound
    report = desk.apply(other)
    assert '轨道锁着' in str(report)
    assert desk.clip('s01/picture/p1') == picture and sounds() == kept
    assert '新标题' in str(desk.clip('s01/layer/l1').effects)

    other['shots'][0]['picture'] = []
    assert '轨道锁着' in str(desk.apply(other))
    assert desk.clip('s01/picture/p1') == picture and sounds() == kept

    other = copy.deepcopy(sheet)
    other['shots'][2]['picture'][0]['out'] = 12
    other['shots'][2]['picture'].append({'id': 'p2', 'media': 'pv', 'in': 2, 'out': 3, 'audio': 'full'})
    desk.apply(other)
    assert desk.track_of(desk.clip('s03/picture/p2').id).id != home.id and sounds() == kept


# ---------------------------------------------------------------- the header

def test_the_button_stands_under_the_lock_of_the_picture():
    for height in (24, 36, 44, 58, 120):
        row = QRectF(0, 100, 228, height)
        assert ACTIONS['audio'] == ('muted', 'solo', 'locked', 'delete')
        assert button_rect('audio', 'locked', row) == button_rect('video', 'locked', row)
        assert button_rect('audio', 'delete', row) == button_rect('video', 'more', row)
        for action in ACTIONS['audio']:
            center = button_rect('audio', action, row).center()
            assert action_at('audio', center.x(), center.y(), row) == action


def test_click_menu_message_and_reopen_in_the_workbench(project, tmp_path, monkeypatch):
    from .studio_layers import opened
    path = save_project(project, tmp_path / 'page.2byteproj')
    with opened(path, monkeypatch) as page:
        t, p = page.timeline, page.project
        t.set_visible_window(0, 12_000)
        t.set_track_heights({'audio': 40})
        APP.processEvents()

        def press(kind, name, action):
            row = (t._audio_track_rects() if kind == 'audio' else t._video_track_rects())[name]
            point = button_rect(kind, action, row).center().toPoint()
            t._update_hover(point) if hasattr(t, '_update_hover') else QTest.mouseMove(t, point)
            QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, point)
            APP.processEvents()

        def locks():
            return [track.id for track in (*p.video_tracks, *p.audio_tracks) if track.locked]

        press('audio', 'A3', 'locked')
        assert locks() == ['A3']
        page.undo_stack.undo()
        assert locks() == []
        page.undo_stack.redo()

        # Pressing a clip of it says why nothing moves.
        said = []
        t.edit_blocked.connect(said.append)
        row = t._audio_track_rects()['A3']
        start = QPoint(round(t._time_to_x(1000)), round(row.center().y()))
        before = state(p)
        QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(t, start + QPoint(120, 0))
        QTest.mouseRelease(t, Qt.LeftButton, Qt.NoModifier, start + QPoint(120, 0))
        APP.processEvents()
        assert state(p) == before and any('锁定' in text for text in said)

        # Muting and listening alone go on working; the volume does not.
        press('audio', 'A3', 'muted')
        press('audio', 'A3', 'solo')
        assert lane(p, 'A3').muted and lane(p, 'A3').soloed and locks() == ['A3']
        count = page.undo_stack.count()
        page._audio_track_action('A3', 'gain')
        press('audio', 'A3', 'delete')
        assert page.undo_stack.count() == count and lane(p, 'A3').clips

        # The sound of a picture alone, then with its picture.
        press('audio', 'A2', 'locked')
        assert locks() == ['A2', 'A3']
        press('audio', 'A2', 'locked')
        press('video', 'V2', 'locked')
        assert locks() == ['V2', 'A2', 'A3']
        press('audio', 'A2', 'locked')
        assert locks() == ['V2', 'A2', 'A3'] and 'V2' in page.save_state.text()
        press('audio', 'A2', 'muted')
        assert not lane(p, 'A2').muted                      # as before: a locked picture track keeps its switches
        press('video', 'V2', 'locked')
        assert locks() == ['A3']

        # A fade on it stays too.
        from twobyteasr.studio.studio_transition_ui import apply_default, delete_selected
        from twobyteasr.timeline.studio_transitions import transition_records
        press('audio', 'A3', 'locked')
        t.selected_audio_clip_ids = {lane(p, 'A3').clips[0].id}
        apply_default(page, 'audio', 'in')
        fades = copy.deepcopy(transition_records(p, 'audio'))
        assert len(fades) == 1, page.save_state.text()
        press('audio', 'A3', 'locked')
        t.selected_audio_clip_ids = {lane(p, 'A3').clips[0].id}
        t.selected_transition_id = fades[0]['id']
        delete_selected(page)
        apply_default(page, 'audio', 'out')
        assert transition_records(p, 'audio') == fades and locks() == ['A3']

        # The right-click menu has the entry of the picture tracks.
        from twobyteasr.design import studio_theme
        from twobyteasr.timeline.studio_track_delete import track_menu
        made = []
        create = studio_theme.create_studio_menu

        def keep(parent):
            menu = create(parent)
            menu.exec = lambda *_args: None
            made.append(menu)
            return menu
        monkeypatch.setattr(studio_theme, 'create_studio_menu', keep)
        track_menu(page, 'audio', 'A3', QPoint(0, 0))
        texts = {action.text(): action for action in made[-1].actions()}
        assert '解锁轨道' in texts and not made[-1].actions()[-1].isEnabled()
        texts['解锁轨道'].trigger()
        assert locks() == []
        track_menu(page, 'audio', 'A3', QPoint(0, 0))
        next(action for action in made[-1].actions() if action.text() == '锁定轨道').trigger()
        assert locks() == ['A3'] and made[-1].actions()[-1].isEnabled()
        from twobyteasr.projects.unified_document import attached
        if attached(p) is None:
            saved = save_project(p, tmp_path / 'again.2byteproj')
        else:
            from pathlib import Path
            from time import monotonic
            from unittest.mock import patch
            from PySide6.QtWidgets import QFileDialog

            saved = tmp_path / 'again.2byteproj'
            before = path.read_bytes()
            with pytest.raises(RuntimeError, match="已绑定工程必须通过工作台提交并保存"):
                save_project(p, saved)
            assert not saved.exists()
            done = []
            page.session.project_path = None
            with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(saved), '')) as choose:
                page.save(on_finished=lambda target, error: done.append((target, error)))
            choose.assert_called_once()
            limit = monotonic() + 30
            while not done and monotonic() < limit:
                QTest.qWait(20)
            assert len(done) == 1 and done[0][1] is None, (done, page.save_state.text())
            assert Path(done[0][0]) == page.project_path == saved and saved.is_file()
            assert path.read_bytes() == before
    assert [track.id for track in load_project(saved).audio_tracks if track.locked] == ['A3']


def test_a_locked_sound_holds_its_own_picture_and_nothing_else(project):
    """Splitting leaves the overlay with the locked sound whole; a ripple may not take the captions off the recording."""
    from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
    lane(project, 'A2').locked = True
    command = playhead_edit_command(project, 'split', 3000)
    command.redo()
    assert len(lane(project, 'V1').clips) == 2 and len(lane(project, 'V2').clips) == 1
    command.undo()
    lane(project, 'A2').locked = False
    lane(project, 'A1').locked = True
    before, cues = state(project), copy.deepcopy(project.cues)
    for action in ('ripple_end', 'ripple_start'):
        for track in ('', 'V2', 'A3'):
            with pytest.raises(ValueError, match='锁定'):
                playhead_edit_command(project, action, 2500, target_track_id=track)
    assert state(project) == before and project.cues == cues
