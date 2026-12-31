"""2026-12-23 (user, two screenshots): 「抠为静态图片」 put down a picture one frame long. It could hardly be
seen, and pulling at its edge moved it instead of making it longer.

Every still now starts with the same length (``still_length``, 3 s and a setting), a clip has both its ends at
every zoom, and a still from an older project is pulled out like any other.
"""
import json
import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import (StudioMedia, SubtitleProject, VideoClip, VideoTrack, studio_settings_path)
from twobyteasr.projects.studio_project_controller import load_project, save_project
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.timeline import still_length
from twobyteasr.timeline.freeze_frame import FREEZE_ASSET_MS, FreezeFrameCommand, freeze_asset
from twobyteasr.timeline.object_masks import EFFECT_KEY, ObjectMask, Shape, extract_command
from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection, resolve_insert_targets
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_media_pool import add_media_asset

FILM_MS = 2_300_000          # the user's recording: 38 minutes
AT = 1_000_000


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def cut_out(folder):
    """A 32 × 18 picture, the left half clear."""
    pixels = np.zeros((18, 32, 4), np.uint8)
    pixels[:, 16:] = 40, 90, 220, 255
    return freeze_asset(pixels, source_asset_id='film', source_name='录屏.mp4', source_ms=AT, directory=folder)


@pytest.fixture
def old_project(app, tmp_path):
    """What the version before left behind: the picture of a cut-out on V2, one frame long."""
    film = tmp_path / 'film.mp4'
    film.write_bytes(b'0')
    project = SubtitleProject(media=StudioMedia(path=str(film), duration_ms=FILM_MS, width=320, height=180))
    project.validate()
    picture = cut_out(tmp_path / 'made')
    project.media_pool.append(picture)
    mask = ObjectMask.new(0, Shape.box('rect', (.5, 0, 1, 1)), FREEZE_ASSET_MS)
    clip = VideoClip('still', picture.asset_id, 0, 33, AT, AT + 33, audio_enabled=False,
                     effects={EFFECT_KEY: [dict(mask.to_dict(), use='cutout')]})
    project.video_tracks.append(VideoTrack('V2', 'V1 · 透明前景', [clip], z_index=1))
    project.validate()
    return project


def still_of(project):
    return next(clip for track in project.video_tracks for clip in track.clips if clip.id == 'still')


def span(project):
    clip = still_of(project)
    return clip.timeline_in_ms, clip.timeline_out_ms


@pytest.fixture
def timeline(old_project):
    t = WaveformTimeline()
    t.thumbnail_requests_enabled = False
    t.resize(1200, 520)
    t.set_project(old_project)
    t.set_snap_enabled(False)
    t.show()
    t.stack = QUndoStack()

    def commit(action):
        def run(track_id, clip_id, start, end=None):
            values = dict(start=start) if end is None else dict(start=start, end=end)
            t.stack.push(clip_edit_command(t.project, track_id, action, clip_id=clip_id, **values))
            t.refresh_media_graph()
        return run
    t.video_clip_trim_committed.connect(commit('trim'))
    t.video_clip_move_committed.connect(commit('move'))
    yield t
    t.close()
    t.deleteLater()
    QApplication.processEvents()


def show_still(t, window):
    t.set_visible_window(max(0, AT - window // 2), window)
    QApplication.processEvents()


def drag(t, x, by):
    """Press at ``x`` on the still's lane, pull ``by`` pixels, let go: the events the mouse gives."""
    y = round(t._video_track_rect('V2').center().y())
    QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, QPoint(round(x), y))
    mode = t._clip_drag and t._clip_drag['mode']
    for part in (.3, .7, 1):
        at = QPointF(round(x + by * part), y)
        QApplication.sendEvent(t, QMouseEvent(QEvent.MouseMove, at, QPointF(t.mapToGlobal(at.toPoint())), Qt.NoButton,
                                              Qt.LeftButton, Qt.NoModifier))
    QTest.mouseRelease(t, Qt.LeftButton, Qt.NoModifier, QPoint(round(x + by), y))
    return mode


def pixels(t, ms):
    return ms * (t._content_right() - t.TRACK_HEADER_WIDTH) / t.visible_duration_ms


# one frame seen from close by to over the whole recording; at the last two it is less than a pixel wide
@pytest.mark.parametrize('length', [33, 3000])
@pytest.mark.parametrize('window', [1_300, 12_000, 240_000, FILM_MS])
def test_both_ends_pull_out_and_the_middle_moves(timeline, window, length):
    t = timeline
    if length != 33:
        clip_edit_command(t.project, 'V2', 'trim', clip_id='still', start=AT, end=AT + length).redo()
        t.refresh_media_graph()
        window = max(window, 8_000)
    show_still(t, window)
    tolerance = 2 * window / (t._content_right() - t.TRACK_HEADER_WIDTH) + 34      # two pixels and a frame
    end = t._time_to_x(AT + length)
    assert drag(t, end + 5, 120) == 'trim_right'
    start, stop = span(t.project)
    assert start == AT and abs(stop - (AT + length) - 120 * window / (t._content_right() - t.TRACK_HEADER_WIDTH)) <= tolerance
    t.stack.undo()
    t.refresh_media_graph()
    assert span(t.project) == (AT, AT + length)
    assert drag(t, t._time_to_x(AT) - 5, -80) == 'trim_left'
    start, stop = span(t.project)
    assert stop == AT + length and abs(AT - start - 80 * window / (t._content_right() - t.TRACK_HEADER_WIDTH)) <= tolerance
    # The cut-out reaches as far as its picture: the part pulled out at the front is not left clear.
    assert still_of(t.project).effects[EFFECT_KEY][0]['start_ms'] <= still_of(t.project).source_in_ms
    t.stack.undo()
    t.refresh_media_graph()
    assert drag(t, t._time_to_x(AT + length / 2), 60) == 'move'
    start, stop = span(t.project)
    assert start > AT and stop - start == length
    t.stack.undo()
    assert span(t.project) == (AT, AT + length)


def test_inside_a_narrow_clip_the_ends_share_it_with_the_middle(timeline):
    """The clip of the screenshot: about 24 px wide, taken hold of just inside its edge."""
    t = timeline
    show_still(t, 1_300)
    left, right = t._time_to_x(AT), t._time_to_x(AT + 33)
    assert 20 < right - left < 32
    for x, zone in ((left + 2, 'trim_left'), (right - 2, 'trim_right'), ((left + right) / 2, None)):
        hit = t._media_edge_at(QPoint(round(x), round(t._video_track_rect('V2').center().y())))
        assert (hit and hit[2]) == zone
    assert drag(t, right - 3, 200) == 'trim_right' and span(t.project)[1] > AT + 200
    # wide enough again, and further: 5, 10, 30 seconds and more
    for length in (5_000, 10_000, 30_000, 900_000):
        show_still(t, length * 3)
        want = pixels(t, length - (span(t.project)[1] - AT))
        assert drag(t, t._time_to_x(span(t.project)[1]) + 3, want) == 'trim_right'
        assert abs(span(t.project)[1] - AT - length) <= length / 100 + 34


def test_the_end_snaps_to_the_playhead(timeline):
    t = timeline
    t.set_snap_enabled(True)
    show_still(t, 20_000)
    t.set_playhead(AT + 4_321)
    end = t._time_to_x(AT + 33)
    drag(t, end + 6, pixels(t, 4_321 - 33) + 3)
    assert abs(span(t.project)[1] - (AT + 4_321)) <= 17             # on the frame nearest to it


def test_a_longer_still_is_saved_split_copied_and_goes_back(old_project, tmp_path):
    first = save_project(old_project, tmp_path / 'old.2byteproj')
    before, sounds = first.read_bytes(), len(old_project.audio_tracks)
    opened = load_project(first)
    assert first.read_bytes() == before and span(opened) == (AT, AT + 33)       # opening changes nothing
    stack = QUndoStack()
    stack.push(clip_edit_command(opened, 'V2', 'trim', clip_id='still', start=AT - 1_500, end=AT + 30_000))
    again = load_project(save_project(opened, tmp_path / 'long.2byteproj'))
    assert span(again) == (AT - 1_500, AT + 30_000) and len(again.audio_tracks) == sounds
    assert [track.id for track in again.video_tracks] == [track.id for track in old_project.video_tracks]
    assert again.video_tracks[0].clips == old_project.video_tracks[0].clips
    mask = ObjectMask.from_dict(still_of(again).effects[EFFECT_KEY][0])
    clip = still_of(again)
    assert mask.active_at(clip.source_in_ms) and mask.active_at(clip.source_out_ms - 1) and mask.use == 'cutout'
    split = clip_edit_command(again, 'V2', 'split', clip_id='still', time_ms=AT + 10_000)
    split.redo()
    lane = next(track for track in again.video_tracks if track.id == 'V2')
    assert [(c.timeline_in_ms, c.timeline_out_ms) for c in lane.clips] == [(AT - 1_500, AT + 10_000), (AT + 10_000, AT + 30_000)]
    # A copy keeps the length, though the picture's own is shorter or a file's is five seconds.
    right = lane.clips[1]
    copied = SourceSelection(right.asset_id, right.source_in_ms, right.source_out_ms, 'video')
    SourceInsertCommand(again, copied, AT + 60_000, *resolve_insert_targets(again, copied, AT + 60_000)).redo()
    assert (AT + 60_000, AT + 80_000) in [(c.timeline_in_ms, c.timeline_out_ms) for track in again.video_tracks for c in track.clips]
    stack.undo()
    assert span(opened) == (AT, AT + 33)
    stack.redo()
    assert span(opened) == (AT - 1_500, AT + 30_000)


def new_clips(project, before):
    return [clip for track in project.video_tracks for clip in track.clips if clip.id not in before]


def every_way_in(project, folder):
    """{the way: the clip it made}, each at its own place on the timeline."""
    from PIL import Image
    from twobyteasr.studio.asset_vault_ui import VaultInsert
    from twobyteasr.studio.studio_helpers import probe_media_identity
    from twobyteasr.studio.studio_media_drop import MediaDropCommand, PlacedMediaDropCommand
    from twobyteasr.timeline.agent_handoff import overlay_command
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import apply_placement, placement_plan
    names, sounds = {}, len(project.audio_tracks)
    for name in ('pool.png', 'drop.jpg', 'placed.png', 'sticker.png', 'plan.png', 'ai.png'):
        names[name] = path = folder / name
        Image.new('RGB' if name.endswith('jpg') else 'RGBA', (40, 24), (200, 60, 60)).save(path)
    result = {}

    def step(name, command):
        before = {clip.id for track in project.video_tracks for clip in track.clips}
        command.redo()
        made = new_clips(project, before)
        assert len(made) == 1, name
        assert len(project.audio_tracks) == sounds, name                   # a picture brings no sound lane
        result[name] = made[0]

    def identity(name):
        return probe_media_identity(names[name])

    def as_result(name):
        row = identity(name)
        return SimpleNamespace(**{**row, 'source_path': str(names[name]), 'error': '', 'audio_streams': [], 'has_audio': False})
    pool = add_media_asset(project, names['pool.png'], duration_ms=5_000, materialize_audio=False,
                           video_metadata=dict(has_video=True, width=40, height=24), audio_metadata=dict(has_audio=False))
    chosen = SourceSelection.capture(project, pool.asset_id)
    step('pool', SourceInsertCommand(project, chosen, 100_000, *resolve_insert_targets(project, chosen, 100_000)))
    step('drop', MediaDropCommand(project, [as_result('drop.jpg')], 200_000))
    step('placed', PlacedMediaDropCommand(project, [as_result('placed.png')], 300_000, new_track_index=2))
    step('library', VaultInsert(project, str(names['sticker.png']), identity('sticker.png'), 400_000))
    step('pasted', VaultInsert(project, str(names['sticker.png']), identity('sticker.png'), 450_000, pip=True))
    plan = placement_plan(project, pool.asset_id, 'video', timeline_in_ms=500_000)
    assert plan['timeline_out_ms'] - 500_000 == still_length.default_still_ms()
    step('plan', media_graph_command(project, 'plan', lambda working: apply_placement(working, plan)))
    step('freeze', FreezeFrameCommand(project, cut_out(folder / 'made'), 600_000))
    step('ai', overlay_command(project, str(names['ai.png']), start_s=700.)[0])
    source = project.video_tracks[0].clips[0]
    mask = ObjectMask.new(0, Shape.box('rect', (.1, .1, .9, .9)), FILM_MS)
    source.effects[EFFECT_KEY] = [mask.to_dict()]
    picture = cut_out(folder / 'made')
    held = ObjectMask.new(0, Shape.box('rect', (.5, 0, 1, 1)), FREEZE_ASSET_MS)
    step('cutout', extract_command(project, project.video_tracks[0].id, source.id, mask.id, still=(picture, held), position_ms=800_000)[0])
    return result


@pytest.mark.parametrize('seconds,wanted', [(None, 3_000), (12.5, 12_500)])
def test_every_still_starts_with_the_same_length(old_project, tmp_path, seconds, wanted):
    path = studio_settings_path()
    kept = path.read_bytes() if path.is_file() else None
    try:
        if seconds is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = json.loads(kept) if kept else {}
            payload['studio_preferences'] = {**(payload.get('studio_preferences') or {}), still_length.SETTING: seconds}
            path.write_text(json.dumps(payload), encoding='utf-8')
        assert still_length.default_still_ms() == wanted
        sounds = len(old_project.audio_tracks)
        made = every_way_in(old_project, tmp_path)
        assert {name: clip.timeline_out_ms - clip.timeline_in_ms for name, clip in made.items()} == dict.fromkeys(made, wanted)
        assert {name: clip.source_out_ms - clip.source_in_ms for name, clip in made.items()} == dict.fromkeys(made, wanted)
        saved = load_project(save_project(old_project, tmp_path / 'all.2byteproj'))
        assert len(saved.audio_tracks) == sounds
        # and all of them pull out, at both ends
        for clip in made.values():
            track = next(track for track in saved.video_tracks for each in track.clips if each.id == clip.id)
            clip_edit_command(saved, track.id, 'trim', clip_id=clip.id, start=clip.timeline_in_ms - 2_000,
                              end=clip.timeline_in_ms + 40_000).redo()
    finally:
        if seconds is not None:
            path.write_bytes(kept) if kept is not None else path.unlink()


def test_cut_outs_share_the_lane_above_while_there_is_room(old_project, tmp_path):
    project = old_project
    source = project.video_tracks[0].clips[0]
    mask = ObjectMask.new(0, Shape.box('rect', (.1, .1, .9, .9)), FILM_MS)
    source.effects[EFFECT_KEY] = [dict(mask.to_dict(), use='cutout')]             # a used mask stays on the film
    held = ObjectMask.new(0, Shape.box('rect', (.5, 0, 1, 1)), FREEZE_ASSET_MS)
    film, stack = source.to_dict() if hasattr(source, 'to_dict') else dict(vars(source)), QUndoStack()

    def cut(at):
        command, lane, clip = extract_command(project, project.video_tracks[0].id, source.id, mask.id,
                                              still=(cut_out(tmp_path / 'made'), held), position_ms=at)
        stack.push(command)
        return lane, clip
    assert cut(50_000)[0] == 'V2'                       # free there
    beside, _ = cut(AT)                                 # taken there: a lane of its own, right above the film
    order = [track.id for track in sorted(project.video_tracks, key=lambda track: track.z_index)]
    assert beside not in ('V1', 'V2') and order == [project.video_tracks[0].id, beside, 'V2']
    assert (source.to_dict() if hasattr(source, 'to_dict') else dict(vars(source))) == film
    stack.undo()
    stack.undo()
    assert [clip.id for clip in project.video_tracks[1].clips] == ['still'] and len(project.video_tracks) == 2
    stack.redo()
    assert len(project.video_tracks[1].clips) == 2 and len(project.media_pool) == 3


def test_a_cut_out_never_lands_on_the_main_track_when_that_stands_above(old_project, tmp_path):
    """The main track's clips are rebuilt from the edit sequence, which would drop the still."""
    project = old_project
    main, other = project.video_tracks
    project.studio_state['primary_video_track_id'] = main.id
    source = other.clips[0]
    source.timeline_in_ms, source.timeline_out_ms, source.source_out_ms = 0, 60_000, 60_000
    main.clips.clear()                                                            # room there
    main.z_index, other.z_index = 1, 0
    mask = ObjectMask.new(0, Shape.box('rect', (.1, .1, .9, .9)), FREEZE_ASSET_MS)
    source.effects[EFFECT_KEY] = [dict(mask.to_dict(), use='cutout')]
    held = ObjectMask.new(0, Shape.box('rect', (.5, 0, 1, 1)), FREEZE_ASSET_MS)
    command, lane, _clip = extract_command(project, other.id, source.id, mask.id,
                                           still=(cut_out(tmp_path / 'made'), held), position_ms=5_000)
    command.redo()
    assert lane not in (main.id, other.id) and not next(t for t in project.video_tracks if t.id == main.id).clips


# ---------------------------------------------------------------- the right-click menu

def page_of(project, playhead):
    from PySide6.QtWidgets import QWidget
    said, page = [], QWidget()
    page.project, page.undo_stack, page.timeline = project, QUndoStack(), SimpleNamespace(playhead_ms=playhead)
    page.save_state = SimpleNamespace(text=lambda: said[-1])
    page._show_studio_hint = said.append

    def commit(track_id, action, **values):                  # the page's own, without a window to tell
        try:
            page.undo_stack.push(clip_edit_command(project, track_id, action, **values))
        except ValueError as error:
            said.append(str(error))
            return False
        return True
    page._commit_clip_edit = commit
    return page


def test_the_menu_sets_and_stretches(app, old_project, monkeypatch):
    from PySide6.QtWidgets import QMenu
    from twobyteasr.studio import clip_length_menu as menus
    project = old_project
    film = project.video_tracks[0]
    page = page_of(project, AT + 7_000)
    menu = QMenu()
    sub = menus.add_menu(page, menu, project.video_tracks[1], still_of(project))
    entries = {action.data(): action for action in sub.actions() if action.data()}
    assert list(entries) == ['set', 'playhead', 'place', 'next', 'default'] and entries['playhead'].isEnabled()
    assert menus.add_menu(page, menu, film, film.clips[0]) is None               # a film's length is its own
    entries['playhead'].trigger()
    assert span(project) == (AT, AT + 7_000)
    # Alone on its lane, the next stop is the next cut of the film under it; with a neighbour, the neighbour.
    clip_edit_command(project, film.id, 'split', clip_id=film.clips[0].id, time_ms=AT + 20_000).redo()
    assert menus.run(page, 'next', 'V2', 'still') and span(project) == (AT, AT + 20_000)
    page.timeline.playhead_ms = AT - 4_000
    assert menus.run(page, 'playhead', 'V2', 'still') and span(project) == (AT - 4_000, AT + 20_000)
    assert menus.run(page, 'default', 'V2', 'still') and span(project) == (AT - 4_000, AT - 1_000)

    typed = []

    def answer(dialog):
        dialog.field.setText(typed[0])
        dialog.accept()
        return dialog.result()
    monkeypatch.setattr(menus.TimeDialog, 'exec', answer)
    for text, length in (('5', 5_000), ('1:30', 90_000), ('0:00:12.5', 12_500)):
        typed[:] = [text]
        assert menus.run(page, 'set', 'V2', 'still') and span(project) == (AT - 4_000, AT - 4_000 + length)
    typed[:] = ['0:16:50.250']
    assert menus.run(page, 'place', 'V2', 'still') and span(project)[1] == 1_010_250
    neighbour = VideoClip('after', still_of(project).asset_id, 0, 3_000, AT + 30_000, AT + 33_000, audio_enabled=False)
    project.video_tracks[1].clips.append(neighbour)
    page.undo_stack.clear()
    dialog = menus.length_dialog(page, project.video_tracks[1], still_of(project))
    ok = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
    for text, usable in (('34', True), ('34.001', False), ('0', False), ('abc', False), ('-3', False), ('', False)):
        dialog.field.setText(text)
        assert ok.isEnabled() is usable, text
    assert '34' in menus.length_dialog(page, project.video_tracks[1], still_of(project)).note
    assert menus.run(page, 'next', 'V2', 'still') and span(project)[1] == AT + 30_000
    assert not menus.run(page, 'next', 'V2', 'still')                             # it is there already
    page.undo_stack.undo()
    assert span(project)[1] == 1_010_250
    menu.deleteLater()
    page.deleteLater()
    app.processEvents()


def test_a_stretch_without_room_is_not_offered_and_says_why(app, old_project):
    """恢复默认时长 and 延长到播放头 could be chosen with another clip right behind, and then nothing changed."""
    from PySide6.QtWidgets import QMenu
    from twobyteasr.studio import clip_length_menu as menus
    project, lane = old_project, old_project.video_tracks[1]
    page, menu = page_of(project, AT + 7_000), QMenu()

    def offered():
        sub = menus.add_menu(page, menu, lane, still_of(project))
        return {action.data(): (action.isEnabled(), action.toolTip()) for action in sub.actions() if action.data() in ('playhead', 'default')}
    assert [usable for usable, _why in offered().values()] == [True, True]
    lane.clips.append(VideoClip('after', still_of(project).asset_id, 0, 3_000, AT + 2_000, AT + 5_000, audio_enabled=False))
    assert offered() == dict.fromkeys(('playhead', 'default'), (False, '那里已经有别的片段'))
    page.timeline.playhead_ms = AT + 1_500                                       # short of the neighbour: there is room
    assert offered()['playhead'][0] and not offered()['default'][0]
    lane.clips.append(VideoClip('before', still_of(project).asset_id, 0, 1_000, AT - 3_000, AT - 2_000, audio_enabled=False))
    page.timeline.playhead_ms = AT - 2_500                                       # the start would run into the one before
    assert offered()['playhead'] == (False, '那里已经有别的片段')
    menu.deleteLater()
    page.deleteLater()
    app.processEvents()


# ---------------------------------------------------------------- the same picture in the export

@pytest.mark.skipif(not ffmpeg_tool().is_file(), reason='bundled ffmpeg required')
def test_the_export_shows_the_pulled_out_part_like_the_preview(app, tmp_path):
    """Pulled out at both ends, saved and opened again: at a moment the still did not reach when it was cut out,
    the preview's plan and the export's hold the same clips, and the exported frame is the film with the still's
    own transparent picture laid over it."""
    import av
    from fractions import Fraction
    from PySide6.QtGui import QImage, QPainter
    from twobyteasr.exports.frame_export import decode_frame
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.playback.masked_picture import masked_picture
    from twobyteasr.playback.playback_plan import playback_plan
    from twobyteasr.system.processes import run_hidden_subprocess
    from twobyteasr.timeline.freeze_frame import selection_picture
    film = tmp_path / 'film.mp4'                       # its colours turn with time: a frame of 2 s is unlike one of 6 s
    run_hidden_subprocess([str(ffmpeg_tool()), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=8,hue=h=45*t',
                           '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', str(film)],
                          purpose='still length fixture', check=True, timeout=20)
    project = SubtitleProject(media=StudioMedia(path=str(film), duration_ms=8_000, width=320, height=180))
    project.validate()
    asset, base = project.media_pool[0], project.video_tracks[0]
    asset.video_metadata.update(has_video=True, width=320, height=180, fps=30)
    asset.audio_metadata = {'has_audio': False}
    mask = ObjectMask.new(2_000, Shape.box('ellipse', (.12, .15, .5, .8)), 100)
    base.clips[0].effects[EFFECT_KEY] = [mask.to_dict()]
    still = selection_picture(asset, base.clips[0].effects, 2_000, mask, 2_000, directory=tmp_path / 'made')
    command, lane, made = extract_command(project, base.id, base.clips[0].id, mask.id, still=still, position_ms=2_000)
    command.redo()
    clip_edit_command(project, lane, 'trim', clip_id=made, start=500, end=7_500).redo()
    project = load_project(save_project(project, tmp_path / 'pulled.2byteproj'))
    clip = next(clip for track in project.video_tracks for clip in track.clips if clip.id == made)
    assert (clip.timeline_in_ms, clip.timeline_out_ms) == (500, 7_500)
    graph, plan = capture_video_graph(project), playback_plan(project)
    for ms in (0, 499, 500, 1_999, 2_000, 4_999, 5_000, 6_000, 7_499, 7_500):
        shown = [(each.id, each.source_in_ms + ms - each.timeline_in_ms) for _track, each in plan.video_at(ms)]
        written = [(each['id'], each['source_in_ms'] + ms - each['timeline_in_ms']) for track in graph['video_tracks']
                   for each in track['clips'] if each['timeline_in_ms'] <= ms < each['timeline_out_ms']]
        assert shown == written and (made in dict(shown)) == (500 <= ms < 7_500), ms
    (tmp_path / 'none.ass').write_text('[Script Info]\nScriptType: v4.00+\nPlayResX: 320\nPlayResY: 180\n\n'
                                       '[V4+ Styles]\nFormat: Name, Fontname, Fontsize\nStyle: Default,Arial,20\n\n[Events]\n'
                                       'Format: Layer, Start, End, Style, Text\nDialogue: 0,0:00:00.00,0:00:00.01,Default,\n', 'utf-8')
    job = RenderJob(str(film), str(tmp_path / 'none.ass'), str(tmp_path / 'export.mkv'),
                    RenderSettings(container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none', fps=30, quality=0,
                                   pixel_format='yuv444p'), start_seconds=6., duration_seconds=.2, video_graph=graph)
    with av.open(str(run_render_job(ffmpeg_tool(), job))) as movie:
        exported = next(movie.decode(video=0)).to_ndarray(format='rgb24').astype(int)
    source, picture = clip.source_in_ms + 6_000 - clip.timeline_in_ms, next(a for a in project.media_pool if a.asset_id == clip.asset_id)
    layer = masked_picture(decode_frame(picture.canonical_source, Fraction(source, 1000))[0],
                           [ObjectMask.from_dict(row) for row in clip.effects[EFFECT_KEY]], source)

    def array(image):
        image = image.convertToFormat(QImage.Format_RGBA8888)
        return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4)[:, :image.width()].astype(int)
    preview = decode_frame(film, Fraction(6))[0].convertToFormat(QImage.Format_ARGB32_Premultiplied)
    bare, alpha = array(preview)[..., :3], array(layer)[..., 3]
    painter = QPainter(preview)
    painter.drawImage(preview.rect(), layer)
    painter.end()
    preview.save(str(tmp_path / 'preview.png'))
    pixels = np.ascontiguousarray(exported.astype(np.uint8))
    QImage(pixels.data, 320, 180, 960, QImage.Format_RGB888).save(str(tmp_path / 'export.png'))
    away, off = np.abs(array(preview)[..., :3] - exported).mean(axis=2), np.abs(bare - exported).mean(axis=2)
    inside, outside = alpha == 255, alpha == 0
    seen = dict(inside=away[inside].mean(), outside=away[outside].mean(), all=away.mean(), without_the_still=off[inside].mean(),
                covered=inside.mean())
    (tmp_path / 'difference.json').write_text(json.dumps({key: round(float(value), 3) for key, value in seen.items()}), 'utf-8')
    assert seen['inside'] < 6 and seen['outside'] < 6 and seen['without_the_still'] > 25 and .15 < seen['covered'] < .3, seen
