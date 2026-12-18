"""2026-12-18 user reports on the timeline.

* A chosen clip on V2 (with its sound on A2) could not be dragged up or down to another track: a clip chosen
  by a box, by its sound or by a click first moved only in time.
* Alt+click takes only the picture (or only the sound) of a clip; Delete then removes that half and the other
  half stays as a clip of its own, without 「分离音频」 first.
"""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, sync_linked_av_contract
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command, expand_linked_selection


def sample():
    project = SubtitleProject(media=StudioMedia(path='A.mp4', duration_ms=60000))
    project.validate()
    asset = add_media_asset(project, 'B.mp4', duration_ms=20000)
    create_video_track(project, 'V2')
    create_video_track(project, 'V3')
    add_video_clip(project, 'V2', asset.asset_id, timeline_in_ms=15000, source_in_ms=0, source_out_ms=1400)
    add_video_clip(project, 'V2', asset.asset_id, timeline_in_ms=16400, source_in_ms=2000, source_out_ms=3400)
    sync_linked_av_contract(project)
    for item in project.media_pool:
        item.offline = False
    return project


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def timeline():
    widget = WaveformTimeline()
    widget.resize(1400, 700)
    widget.set_project(sample())
    widget.filmstrip_visible = False
    widget.set_visible_window(10000, 22000)
    widget.set_playhead(0)
    widget.show()
    QApplication.processEvents()
    yield widget
    widget.close()
    widget.deleteLater()
    QApplication.processEvents()


def video_point(widget, track, ms):
    return QPoint(round(widget._time_to_x(ms)), round(widget._video_track_rect(track).center().y()))


def audio_point(widget, track, ms):
    return QPoint(round(widget._time_to_x(ms)), round(widget._audio_track_rects()[track].center().y()))


def recorded(widget):
    commits = []
    for name in ('video_clip_move_committed', 'video_clip_reassign_committed', 'group_move_committed', 'edit_blocked'):
        getattr(widget, name).connect(lambda *values, name=name: commits.append((name, values)))
    return commits


def drag(widget, start, end, modifier=Qt.KeyboardModifier.NoModifier):
    QTest.mousePress(widget, Qt.MouseButton.LeftButton, modifier, start)
    for step in range(1, 6):
        QTest.mouseMove(widget, QPoint(start.x(), start.y() + (end.y() - start.y()) * step // 5), 5)
        QApplication.processEvents()
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, modifier, end)
    QApplication.processEvents()


@pytest.mark.parametrize('clicked_first', [False, True])
@pytest.mark.parametrize('target', ['V3', 'V1'])
def test_a_clip_moves_to_the_track_above_or_below(timeline, clicked_first, target):
    commits = recorded(timeline)
    start = video_point(timeline, 'V2', 17000)
    if clicked_first:
        QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        QApplication.processEvents()
    drag(timeline, start, video_point(timeline, target, 17000))
    assert any(name == 'video_clip_reassign_committed' for name, _ in commits), commits


@pytest.mark.parametrize('how', ['chosen', 'by its sound'])
@pytest.mark.parametrize('target', ['V3', 'A3'])
def test_a_chosen_clip_with_its_sound_changes_track(timeline, how, target):
    clip = timeline.project.video_tracks[1].clips[1]
    commits = recorded(timeline)
    if how == 'chosen':     # as a box, a Ctrl+click or the clip list leave it
        timeline._publish_clip_selection(expand_linked_selection(timeline.project, ClipSelection(video_ids={clip.id})))
        start = video_point(timeline, 'V2', 17000)
    else:
        start = audio_point(timeline, 'A2', 17000)
    end = video_point(timeline, 'V3', 17000) if target == 'V3' else audio_point(timeline, 'A3', 17000)
    drag(timeline, start, end)
    assert commits and commits[-1][0] == 'video_clip_reassign_committed', commits
    assert commits[-1][1][:3] == ('V2', 'V3', clip.id), commits


@pytest.mark.parametrize('half', ['video', 'audio'])
def test_alt_click_takes_only_one_half(timeline, half):
    clip = timeline.project.video_tracks[1].clips[1]
    sound = next(c for t in timeline.project.audio_tracks for c in t.clips if c.linked_video_clip_id == clip.id)
    where = video_point(timeline, 'V2', 17000) if half == 'video' else audio_point(timeline, 'A2', 17000)
    QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, where)
    QApplication.processEvents()
    selection = timeline.clip_selection()
    assert selection.alone
    assert (selection.video_ids, selection.audio_ids) == (({clip.id}, set()) if half == 'video' else (set(), {sound.id}))
    QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, where)
    QApplication.processEvents()
    assert not timeline.clip_selection().alone          # a plain click takes both halves again


def test_deleting_the_picture_keeps_the_sound_as_its_own_clip():
    project = sample()
    clip = project.video_tracks[1].clips[1]
    sound = next(c for t in project.audio_tracks for c in t.clips if c.linked_video_clip_id == clip.id)
    place = (sound.timeline_in_ms, sound.timeline_out_ms, sound.source_in_ms)
    command = delete_selection_command(project, ClipSelection(video_ids={clip.id}, alone=True))
    command.redo()
    project.validate()
    assert clip.id not in {c.id for t in project.video_tracks for c in t.clips}
    kept = [c for t in project.audio_tracks for c in t.clips if (c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms) == place]
    assert len(kept) == 1 and not kept[0].linked_video_clip_id and not kept[0].link_group_id
    command.undo()
    project.validate()
    assert clip.id in {c.id for t in project.video_tracks for c in t.clips}
    assert sound.id in {c.id for t in project.audio_tracks for c in t.clips}


def test_deleting_the_sound_keeps_the_picture_silent():
    project = sample()
    clip = project.video_tracks[1].clips[1]
    sound = next(c for t in project.audio_tracks for c in t.clips if c.linked_video_clip_id == clip.id)
    command = delete_selection_command(project, ClipSelection(audio_ids={sound.id}, alone=True))
    command.redo()
    project.validate()
    kept = next(c for t in project.video_tracks for c in t.clips if c.id == clip.id)
    assert kept.audio_enabled is False
    assert not any(c.linked_video_clip_id == clip.id for t in project.audio_tracks for c in t.clips)


def test_a_plain_delete_still_takes_both_halves():
    project = sample()
    clip = project.video_tracks[1].clips[1]
    delete_selection_command(project, ClipSelection(video_ids={clip.id})).redo()
    project.validate()
    assert not any(c.linked_video_clip_id == clip.id for t in project.audio_tracks for c in t.clips)
