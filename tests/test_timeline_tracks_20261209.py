"""2026-12-09 (user, with the 12-09 daily):

* dragging a picture or an adjustment layer up or down onto a taken spot only said "不能重叠";
  it should make a track, as Premiere does;
* a track of pictures and adjustment layers kept an empty A2 under it;
* deleting that A2 deleted V2 as well.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
from twobyteasr.timeline.studio_clip_edit import reassign_clips_command
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import add_media_asset, create_video_track
from twobyteasr.timeline.studio_track_delete import DeleteTrackCommand, delete_label


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def project_with_pool(tmp_path):
    """A 30 s main video on V1 / A1; a picture, a silent clip and a clip with sound in the pool."""
    for name in ("main.mp4", "clip.mp4"):
        (tmp_path / name).write_bytes(b"x")
    Image.new("RGBA", (64, 64), "#ff00ff").save(tmp_path / "mark.png")
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / "main.mp4"), display_name="main.mp4",
                                                duration_ms=30_000, fingerprint="main", width=1920, height=1080),
                              cues=[StudioCue("cue", 0, 1_000, "你好")])
    project.validate()
    project.media_pool[0].audio_metadata["has_audio"] = True
    add_media_asset(project, tmp_path / "mark.png", fingerprint="mark", duration_ms=5_000,
                    video_metadata={"has_video": True, "width": 64, "height": 64},
                    audio_metadata={"has_audio": False}, materialize_audio=False)
    add_media_asset(project, tmp_path / "clip.mp4", fingerprint="clip", duration_ms=4_000,
                    video_metadata={"has_video": True}, audio_metadata={"has_audio": True}, materialize_audio=False)
    project.validate()
    return project


def asset(project, name):
    return next(a.asset_id for a in project.media_pool if a.display_name == name)


def put(project, name, at, target="new", mode="video"):
    selection = SourceSelection.capture(project, asset(project, name), mode)
    command = SourceInsertCommand(project, selection, at, target)
    command.redo()
    return next(c for t in project.video_tracks[1:] for c in t.clips
                if c.asset_id == selection.asset_id and c.timeline_in_ms == at)


def lanes(project):
    return [(t.id, [c.id for c in t.clips]) for t in project.video_tracks]


def audio_of(project, video_track_id):
    return next((g.audio_track_id for g in project.av_track_groups if g.video_track_id == video_track_id), "")


# ---------------------------------------------------------------- a new track on the way

def test_moving_onto_a_taken_spot_can_make_a_track_between(tmp_path):
    project = project_with_pool(tmp_path)
    first = put(project, "mark.png", 2_000)             # V2
    second = put(project, "mark.png", 8_000, "V2")      # V2, beside it
    before = lanes(project)
    stack = QUndoStack()
    # Down towards the main video, which is taken at 8 s: a track between V1 and V2.
    stack.push(reassign_clips_command(project, "V2", "", {second.id}, start=8_000, new_track_index=1))
    order = [t.id for t in project.video_tracks]
    assert order[0] == "V1" and order[2] == "V2" and len(order) == 3
    made = project.video_tracks[1]
    assert [c.id for c in made.clips] == [second.id] and made.clips[0].timeline_in_ms == 8_000
    assert [c.id for c in project.video_tracks[2].clips] == [first.id]
    assert [t.z_index for t in project.video_tracks] == [0, 1, 2]
    assert not audio_of(project, made.id), "a track of pictures has no audio row"
    stack.undo()
    assert lanes(project) == before
    stack.redo()
    assert [t.id for t in project.video_tracks] == order


def test_the_new_track_never_goes_below_the_main_picture_and_can_be_the_top(tmp_path):
    project = project_with_pool(tmp_path)
    clip = put(project, "mark.png", 2_000)
    put(project, "mark.png", 8_000, "V2")
    QUndoStack().push(reassign_clips_command(project, "V2", "", {clip.id}, start=2_000, new_track_index=0))
    assert project.video_tracks[0].id == "V1" and [c.id for c in project.video_tracks[1].clips] == [clip.id]
    top = reassign_clips_command(project, project.video_tracks[1].id, "", {clip.id}, start=3_000, new_track_index=99)
    top.redo()
    assert [c.id for c in project.video_tracks[-1].clips] == [clip.id]
    assert project.video_tracks[-1].clips[0].timeline_in_ms == 3_000


def test_a_clip_with_sound_takes_its_sound_to_the_new_track(tmp_path):
    project = project_with_pool(tmp_path)
    clip = put(project, "clip.mp4", 2_000, mode="av")   # V2 + its audio row
    put(project, "clip.mp4", 10_000, "V2", mode="av")
    stack = QUndoStack()
    stack.push(reassign_clips_command(project, "V2", "", {clip.id}, start=2_000, new_track_index=2))
    made = project.video_tracks[2]
    row = next(t for t in project.audio_tracks if t.id == audio_of(project, made.id))
    assert [c.linked_video_clip_id for c in row.clips] == [clip.id]
    old = next(t for t in project.audio_tracks if t.id == audio_of(project, "V2"))
    assert clip.id not in {c.linked_video_clip_id for c in old.clips}
    stack.undo()
    old = next(t for t in project.audio_tracks if t.id == audio_of(project, "V2"))
    assert clip.id in {c.linked_video_clip_id for c in old.clips}


# ---------------------------------------------------------------- audio rows

def test_a_track_made_with_plus_loses_its_empty_audio_row_once_it_holds_only_pictures(tmp_path):
    project = project_with_pool(tmp_path)
    QUndoStack().push(media_graph_command(project, "新建视频轨", lambda working: create_video_track(working)))
    assert audio_of(project, "V2"), "an empty track still offers a row for sound"
    put(project, "mark.png", 2_000, "V2")
    assert not audio_of(project, "V2")
    assert {t.id for t in project.audio_tracks} == {audio_of(project, "V1")}
    # Sound arriving later brings the row back.
    put(project, "clip.mp4", 12_000, "V2", mode="av")
    assert audio_of(project, "V2")


def test_a_renamed_or_used_audio_row_is_kept(tmp_path):
    project = project_with_pool(tmp_path)
    QUndoStack().push(media_graph_command(project, "新建视频轨", lambda working: create_video_track(working)))
    row = next(t for t in project.audio_tracks if t.id == audio_of(project, "V2"))
    row.name = "旁白"
    put(project, "mark.png", 2_000, "V2")
    assert audio_of(project, "V2") == row.id


def test_deleting_the_audio_row_leaves_the_pictures(tmp_path):
    project = project_with_pool(tmp_path)
    clip = put(project, "clip.mp4", 2_000, mode="av")
    row = audio_of(project, "V2")
    assert delete_label(project, "audio", row) == "删除音频轨道（画面保留）"
    assert delete_label(project, "video", "V2") == "删除视频及关联音频轨"
    stack = QUndoStack()
    stack.push(DeleteTrackCommand(project, "audio", row))
    assert [t.id for t in project.video_tracks] == ["V1", "V2"]
    assert [c.id for c in project.video_tracks[1].clips] == [clip.id]
    assert row not in {t.id for t in project.audio_tracks} and not audio_of(project, "V2")
    project.validate()                                   # validation does not give the sound back
    assert not audio_of(project, "V2")
    stack.undo()
    assert audio_of(project, "V2") == row
    sound = next(t for t in project.audio_tracks if t.id == row)
    assert [c.linked_video_clip_id for c in sound.clips] == [clip.id]
    assert project.video_tracks[1].clips[0].audio_enabled


def test_deleting_the_video_track_still_takes_its_audio_row(tmp_path):
    project = project_with_pool(tmp_path)
    put(project, "clip.mp4", 2_000, mode="av")
    row = audio_of(project, "V2")
    QUndoStack().push(DeleteTrackCommand(project, "video", "V2"))
    assert [t.id for t in project.video_tracks] == ["V1"]
    assert row not in {t.id for t in project.audio_tracks}


# ---------------------------------------------------------------- the drag in the timeline

def timeline_for(project):
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    timeline = WaveformTimeline()
    timeline.resize(1200, 560)
    timeline.set_project(project)
    timeline.set_visible_window(0, 30_000)
    return timeline


def drag(timeline, start, *moves):
    """Press at ``start``, go through ``moves``, release at the last one; what the timeline asked for."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    asked = []
    timeline.video_clip_reassign_committed.connect(lambda *args: asked.append(('reassign', *args)))
    timeline.video_clip_move_committed.connect(lambda *args: asked.append(('move', *args)))
    timeline.edit_blocked.connect(lambda text: asked.append(('blocked', text)))

    def mouse(kind, point, held=Qt.MouseButton.LeftButton):
        return QMouseEvent(kind, QPointF(*point), Qt.MouseButton.LeftButton, held, Qt.KeyboardModifier.NoModifier)

    timeline.mousePressEvent(mouse(QMouseEvent.Type.MouseButtonPress, start))
    for point in moves:
        timeline.mouseMoveEvent(mouse(QMouseEvent.Type.MouseMove, point))
    state = dict(timeline._clip_drag or {})
    timeline.mouseReleaseEvent(mouse(QMouseEvent.Type.MouseButtonRelease, moves[-1], Qt.MouseButton.NoButton))
    return asked, state


def test_dragging_down_onto_the_taken_main_track_asks_for_a_track_between(tmp_path):
    project = project_with_pool(tmp_path)
    put(project, "mark.png", 2_000)
    clip = put(project, "mark.png", 8_000, "V2")
    timeline = timeline_for(project)
    rects = timeline._video_track_rects()
    x = timeline._time_to_x(clip.timeline_in_ms + 2_000)
    asked, state = drag(timeline, (x, rects["V2"].center().y()), (x, rects["V1"].center().y() - 4),
                        (x, rects["V1"].center().y() + 6))
    assert not state['invalid'], state['invalid']
    assert state['new_track_index'] == 1, "the lower half of the main lane still means above it"
    assert asked == [('reassign', 'V2', 'new:1', clip.id, clip.timeline_in_ms)]
    timeline.grab()         # the insertion line paints


def test_dragging_above_the_top_lane_asks_for_a_new_top_track(tmp_path):
    project = project_with_pool(tmp_path)
    put(project, "mark.png", 2_000)
    clip = put(project, "mark.png", 8_000, "V2")
    timeline = timeline_for(project)
    rects = timeline._video_track_rects()
    x = timeline._time_to_x(clip.timeline_in_ms + 2_000)
    asked, state = drag(timeline, (x, rects["V2"].center().y()), (x, rects["V2"].top() - 8))
    assert not state['invalid'], state['invalid']
    assert asked == [('reassign', 'V2', 'new:2', clip.id, clip.timeline_in_ms)]


def test_the_only_clip_of_the_top_lane_dragged_above_it_stays_where_it_is(tmp_path):
    project = project_with_pool(tmp_path)
    clip = put(project, "mark.png", 8_000)
    timeline = timeline_for(project)
    rects = timeline._video_track_rects()
    x = timeline._time_to_x(clip.timeline_in_ms + 2_000)
    asked, state = drag(timeline, (x, rects["V2"].center().y()), (x, rects["V2"].top() - 8))
    assert state['new_track_index'] is None
    assert not [row for row in asked if row[0] == 'reassign']


def test_a_free_spot_on_another_track_is_still_a_plain_move_there(tmp_path):
    project = project_with_pool(tmp_path)
    put(project, "mark.png", 2_000)                     # V2
    clip = put(project, "mark.png", 2_500, "new")       # V3, overlapping V2's clip in time
    assert [t.id for t in project.video_tracks] == ["V1", "V2", "V3"]
    timeline = timeline_for(project)
    rects = timeline._video_track_rects()
    x = timeline._time_to_x(clip.timeline_in_ms + 2_000)
    far = timeline._time_to_x(clip.timeline_in_ms + 2_000 + 12_000)
    asked, state = drag(timeline, (x, rects["V3"].center().y()), (far, rects["V2"].center().y()))
    assert state['new_track_index'] is None and not state['invalid']
    assert asked[0][:3] == ('reassign', 'V3', 'V2')
    # Onto V2's clip instead: a track is made on the side of V2 the pointer is on.
    timeline = timeline_for(project)
    asked, state = drag(timeline, (x, rects["V3"].center().y()), (x, rects["V2"].center().y() + 6))
    assert state['new_track_index'] == 1 and asked[0][2] == 'new:1'
