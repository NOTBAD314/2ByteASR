"""2026-12-10 (user): drag files from Explorer straight into the tracks or onto the picture, and when a
clip is moved up or down show a new track above, one put in between, or one added below -- with a
preview, not a track silently made at the top.
"""
from __future__ import annotations

import os
from concurrent.futures import Future

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QUndoStack
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from twobyteasr.media.media_ingest import MediaIngestResult
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio import timeline_file_drop, timeline_lane_target as lanes
from twobyteasr.studio.studio_media_drop import MediaDropCommand, PlacedMediaDropCommand
from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
from twobyteasr.timeline.studio_media_pool import add_media_asset


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def project_with_pool(tmp_path):
    """30 s main video on V1 / A1, a picture on V2 at 2 s and on V3 at 12 s."""
    for name in ("main.mp4", "clip.mp4", "song.mp3"):
        (tmp_path / name).write_bytes(b"x")
    Image.new("RGBA", (480, 320), "#ff00ff").save(tmp_path / "mark.png")
    Image.new("RGBA", (200, 100), "#00ffff").save(tmp_path / "card.png")
    (tmp_path / "notes.txt").write_text("x", "utf-8")
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / "main.mp4"), display_name="main.mp4",
                                                duration_ms=30_000, fingerprint="main", width=1920, height=1080),
                              cues=[StudioCue("cue", 0, 1_000, "你好")])
    project.validate()
    project.media_pool[0].audio_metadata["has_audio"] = True
    add_media_asset(project, tmp_path / "mark.png", fingerprint="mark", duration_ms=5_000,
                    video_metadata={"has_video": True, "width": 480, "height": 320},
                    audio_metadata={"has_audio": False}, materialize_audio=False)
    project.validate()
    mark = next(a.asset_id for a in project.media_pool if a.display_name == "mark.png")
    for at in (2_000, 12_000):
        SourceInsertCommand(project, SourceSelection.capture(project, mark, "video"), at, "new").redo()
    assert [t.id for t in project.video_tracks] == ["V1", "V2", "V3"]
    return project


@pytest.fixture(autouse=True)
def close_test_timelines(app):
    # Each timeline owns a decoder thread and queued Qt callbacks. Close
    # these before the next synthetic drag starts its event loop.
    from PySide6.QtCore import QCoreApplication, QEvent
    from shiboken6 import isValid
    yield
    while _timelines:
        timeline = _timelines.pop()
        if isValid(timeline):
            owner = timeline.window()
            timeline.close()
            owner.close()
            owner.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


_timelines = []


def timeline_for(project):
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    timeline = WaveformTimeline()
    _timelines.append(timeline)
    timeline.resize(1200, 620)
    timeline.set_project(project)
    timeline.set_visible_window(0, 30_000)
    timeline.snap_enabled = False
    return timeline


def clip_at(project, track_id, at):
    track = next(t for t in project.video_tracks if t.id == track_id)
    return next(c for c in track.clips if c.timeline_in_ms == at)


def drag(timeline, start, *moves, release=True):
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
    timeline.grab()          # the feedback paints
    if release:
        timeline.mouseReleaseEvent(mouse(QMouseEvent.Type.MouseButtonRelease, moves[-1], Qt.MouseButton.NoButton))
    return asked, state


# ---------------------------------------------------------------- which lane a point means

def test_generated_layers_are_made_in_the_size_of_the_canvas(tmp_path):
    from types import SimpleNamespace
    from twobyteasr.studio.studio_media_pool_ui import generator_size
    project = project_with_pool(tmp_path)
    page = SimpleNamespace(project=project)
    assert generator_size(page) == (1920, 1080)
    project.media.path = str(tmp_path / 'mark.png')          # an opening still gives way to the film
    project.media.width, project.media.height = 480, 320
    project.media_pool[0].video_metadata.update(width=1280, height=720)
    project.validate()
    assert generator_size(page) == (1280, 720)
    page.position_overlay = SimpleNamespace(video_width=1080, video_height=1920)
    assert generator_size(page) == (1280, 720)
    project.media.width = project.media.height = 0           # nothing says: what the monitor shows
    assert generator_size(page) == (1080, 1920)


def test_groups_with_unequal_heights_hold_the_seam_and_centre(tmp_path, monkeypatch):
    from PySide6.QtCore import QRectF
    timeline = timeline_for(project_with_pool(tmp_path))
    groups = [('V3', QRectF(0, 100, 800, 44), 144), ('V2', QRectF(0, 144, 800, 44), 254),
              ('V1', QRectF(0, 254, 800, 44), 334)]
    monkeypatch.setattr(lanes, 'lane_groups', lambda _: groups)
    at = lambda y, last=None: lanes.resolve(timeline, QPointF(300, y), last)
    high = at(184)
    assert high.index == 2 and at(205, high) == high
    low = at(208, high)
    assert low.index == 1 and at(193, low) == low
    seam = at(254, low)
    assert seam.kind == 'new' and at(254 - lanes.edge_px(timeline) - 2, seam) == seam
    assert at(220, seam).kind == 'track'
    drag_state = {'track_id': 'V3'}
    assert lanes.reorder_target(timeline, drag_state, 205) == ''
    assert lanes.reorder_target(timeline, drag_state, 208) == 'V2'
    drag_state['target_track_id'] = 'V2'
    assert lanes.reorder_target(timeline, drag_state, 193) == 'V2'
    assert lanes.reorder_target(timeline, drag_state, 190) == ''


def test_points_mean_above_between_on_and_below_the_lanes(tmp_path):
    project = project_with_pool(tmp_path)
    timeline = timeline_for(project)
    rows = timeline._video_track_rects()
    x = QPointF(timeline._time_to_x(20_000), 0)
    at = lambda y: lanes.resolve(timeline, QPointF(x.x(), y))  # noqa: E731
    assert at(rows["V3"].top() - rows["V3"].height() / 2) == lanes.LaneTarget('new', index=3, where='above')
    assert at(rows["V3"].center().y()).kind == 'track' and at(rows["V3"].center().y()).track_id == 'V3'
    seam = at(rows["V2"].top() + 2)                       # just inside V2, under V3's rows
    assert seam.kind == 'new' and seam.index == 2 and seam.where == 'between'
    assert at(rows["V2"].top() - 2).index == 2            # just above the seam, the same place
    low = at(rows["V2"].bottom() - 2)                      # the seam between V2 and V1
    assert low.kind == 'new' and low.index == 1 and low.where == 'between'
    middle = at(rows["V2"].center().y() - 3)
    assert middle.kind == 'track' and middle.track_id == 'V2' and middle.index == 2
    audio = timeline._audio_track_rects()
    below = at(max(r.bottom() for r in audio.values()) + 6)
    assert below.kind == 'none' and below.reason == lanes.MAIN_STAYS, "nothing goes under the main picture"
    assert at(timeline.RULER_HEIGHT - 4).kind == 'none'


def test_below_a_bottom_lane_that_is_not_the_main_picture_is_a_new_bottom_track(tmp_path):
    project = project_with_pool(tmp_path)
    project.video_tracks.append(project.video_tracks.pop(0))        # V1 (main) on top now
    for index, track in enumerate(project.video_tracks):
        track.z_index = index
    timeline = timeline_for(project)
    groups = lanes.lane_groups(timeline)
    bottom = groups[-1][2]
    lane = lanes.resolve(timeline, QPointF(timeline._time_to_x(20_000), bottom + 6))
    if lanes.lowest_new_index(project) == 0:
        assert lane == lanes.LaneTarget('new', index=0, where='below')
    else:                                           # the project keeps V1 at the bottom by itself
        assert lane.kind == 'none'


# ---------------------------------------------------------------- moving clips up and down

def test_a_clip_dragged_to_the_seam_between_two_lanes_asks_for_a_track_there(tmp_path):
    project = project_with_pool(tmp_path)
    clip = clip_at(project, "V3", 12_000)
    timeline = timeline_for(project)
    rows = timeline._video_track_rects()
    x = timeline._time_to_x(14_000)
    asked, state = drag(timeline, (x, rows["V3"].center().y()), (x, rows["V2"].center().y()),
                        (x, rows["V2"].bottom() - 2))
    assert not state['invalid']
    assert state['lane'].where == 'between' and state['new_track_index'] == 1
    assert asked == [('reassign', 'V3', 'new:1', clip.id, 12_000)]


def test_a_free_spot_in_the_middle_of_a_lane_is_a_plain_move_there(tmp_path):
    project = project_with_pool(tmp_path)
    clip = clip_at(project, "V3", 12_000)
    timeline = timeline_for(project)
    rows = timeline._video_track_rects()
    x, far = timeline._time_to_x(14_000), timeline._time_to_x(24_000)
    asked, state = drag(timeline, (x, rows["V3"].center().y()), (far, rows["V2"].center().y()))
    assert state['lane'].kind == 'track' and state['target_track_id'] == 'V2' and state['new_track_index'] is None
    assert asked[0][:4] == ('reassign', 'V3', 'V2', clip.id)


def test_under_the_main_picture_it_says_why_and_changes_nothing(tmp_path):
    project = project_with_pool(tmp_path)
    clip = clip_at(project, "V2", 2_000)
    timeline = timeline_for(project)
    rows, audio = timeline._video_track_rects(), timeline._audio_track_rects()
    x = timeline._time_to_x(4_000)
    asked, state = drag(timeline, (x, rows["V2"].center().y()), (x, max(r.bottom() for r in audio.values()) + 6))
    assert '主画面' in state['invalid']
    assert not [row for row in asked if row[0] == 'reassign'] and [row for row in asked if row[0] == 'blocked']
    assert any(c.id == clip.id for c in project.video_tracks[1].clips)


def test_the_new_lane_is_drawn_where_it_will_appear(tmp_path):
    project = project_with_pool(tmp_path)
    timeline = timeline_for(project)
    rows = timeline._video_track_rects()
    band, line, where = lanes.placeholder(timeline, 3)
    assert where == 'above' and line == rows["V3"].top() and band.bottom() == line
    band, line, where = lanes.placeholder(timeline, 1)
    assert where == 'between' and abs(line - rows["V2"].bottom()) <= max(r.height() for r in timeline._audio_track_rects().values()) + 1
    assert band.top() < line < band.bottom()
    assert lanes.label_for(project, lanes.LaneTarget('new', index=1, where='between')).endswith('V4')
    assert lanes.label_for(project, lanes.LaneTarget('new', index=3, where='above')).endswith('V4')


# ---------------------------------------------------------------- the command behind a file drop

def result(path, ms, *, width=0, height=0, video=True, sound=False):
    return MediaIngestResult(generation=0, project_token="t", source_path=str(path), duration_ms=ms,
                             width=width, height=height, fps=30. if video else 0., has_video=video,
                             has_audio=sound, sample_rate=48_000 if sound else 0, channels=2 if sound else 0,
                             fingerprint=f"fp-{os.path.basename(str(path))}")


def test_dropped_files_go_one_after_another_onto_a_new_track_in_one_undo_step(tmp_path):
    project = project_with_pool(tmp_path)
    before = ([t.id for t in project.video_tracks], len(project.media_pool))
    stack = QUndoStack()
    files = [result(tmp_path / "card.png", 5_000, width=200, height=100),
             result(tmp_path / "clip.mp4", 4_000, width=1280, height=720, sound=True)]
    command = PlacedMediaDropCommand(project, files, 20_000, new_track_index=2)
    stack.push(command)
    order = [t.id for t in project.video_tracks]
    assert command.made_track and order.index(command.track_id) == 2 and len(order) == 4
    made = project.video_tracks[2]
    assert [(c.timeline_in_ms, c.timeline_out_ms) for c in made.clips] == [(20_000, 23_000), (23_000, 27_000)]     # a still starts at 3 s since 2026-12-23
    assert len(project.media_pool) == before[1] + 2
    group = next(g for g in project.av_track_groups if g.video_track_id == made.id)
    sound = next(t for t in project.audio_tracks if t.id == group.audio_track_id)
    assert [c.timeline_in_ms for c in sound.clips] == [23_000], "the video brings its sound"
    assert stack.count() == 1
    stack.undo()
    assert ([t.id for t in project.video_tracks], len(project.media_pool)) == before


def test_a_free_lane_takes_the_files_and_a_taken_one_makes_a_track_beside_it(tmp_path):
    project = project_with_pool(tmp_path)
    free = PlacedMediaDropCommand(project, [result(tmp_path / "card.png", 5_000)], 20_000, track_id="V2",
                                  new_track_index=2)
    free.redo()
    assert not free.made_track and free.track_id == "V2"
    taken = PlacedMediaDropCommand(project, [result(tmp_path / "card.png", 5_000)], 3_000, track_id="V2",
                                   new_track_index=1)
    taken.redo()
    assert taken.made_track and [t.id for t in project.video_tracks].index(taken.track_id) == 1


def test_sound_files_go_on_an_a_lane_of_their_own(tmp_path):
    project = project_with_pool(tmp_path)
    command = PlacedMediaDropCommand(project, [result(tmp_path / "song.mp3", 3_000, video=False, sound=True)],
                                     6_000, new_track_index=3)
    command.redo()
    assert not command.made_track and len(project.video_tracks) == 3
    linked = {g.audio_track_id for g in project.av_track_groups if g.linked}
    lane = next(t for t in project.audio_tracks if any(c.timeline_in_ms == 6_000 for c in t.clips))
    assert lane.id not in linked


def test_a_dropped_sound_file_is_placed_once_and_a_video_keeps_its_sound(tmp_path):
    """2026-12-10 review: a sound file dragged in from outside also landed at 0 ms on a new A lane."""
    project = project_with_pool(tmp_path)
    lanes = len(project.audio_tracks)
    PlacedMediaDropCommand(project, [result(tmp_path / "song.mp3", 6_000, video=False, sound=True)], 4_000,
                           track_id="V3", new_track_index=3).redo()
    PlacedMediaDropCommand(project, [result(tmp_path / "clip.mp4", 4_000, width=1280, height=720, sound=True)],
                           20_000, new_track_index=2).redo()

    def placed(name):
        asset = next(x.asset_id for x in project.media_pool if x.display_name == name)
        return [(c.timeline_in_ms, c.timeline_out_ms) for t in project.audio_tracks for c in t.clips
                if c.asset_id == asset]

    assert placed("song.mp3") == [(4_000, 10_000)]
    assert placed("clip.mp4") == [(20_000, 24_000)], "the video brings its own sound, once"
    assert len(project.audio_tracks) == lanes + 2, "one lane for the song, one row for the video's sound"


def test_a_sound_file_let_go_beside_the_timeline_is_heard_once(tmp_path):
    """Its own A lane and, as a clip without a picture, a new V lane: 6 dB too loud in the film (F48, 2026-12-25)."""
    project = project_with_pool(tmp_path)
    pictures = len(project.video_tracks)
    MediaDropCommand(project, [result(tmp_path / "song.mp3", 6_000, video=False, sound=True),
                               result(tmp_path / "next.mp3", 2_000, video=False, sound=True)], 4_000).redo()
    names = {asset.asset_id: asset.display_name for asset in project.media_pool}
    placed = sorted((names[c.asset_id], c.timeline_in_ms, c.timeline_out_ms) for t in project.audio_tracks for c in t.clips
                    if names[c.asset_id] in ("song.mp3", "next.mp3"))
    assert placed == [("next.mp3", 10_000, 12_000), ("song.mp3", 4_000, 10_000)]
    assert len(project.video_tracks) == pictures


def test_a_picture_dropped_on_the_canvas_is_centred_there_at_its_own_size(tmp_path):
    project = project_with_pool(tmp_path)
    transform = timeline_file_drop.own_size_transform(project, (.75, .3))
    command = PlacedMediaDropCommand(project, [result(tmp_path / "card.png", 5_000, width=200, height=100)], 6_000,
                                     new_track_index=3, transform=transform)
    command.redo()
    clip = project.video_tracks[-1].clips[0]
    assert (clip.transform.position_x, clip.transform.position_y) == (.75, .3)
    assert abs(clip.transform.scale_x - 200 / 1920) < 1e-6, "200x100 on 1920x1080: its own size (fitted by width)"
    made = project.video_tracks[-1].id
    assert not [g for g in project.av_track_groups if g.video_track_id == made], "a track of pictures has no audio row"


# ---------------------------------------------------------------- the drag itself

class Page(QWidget):
    def __init__(self, project):
        super().__init__()
        self.project = project
        self.undo_stack = QUndoStack(self)
        self.save_state = QLabel(self)
        self.timeline = timeline_for(project)
        self.timeline.setParent(self)
        self.timeline.move(0, 0)
        self.video = QWidget(self)
        self.video.setGeometry(0, 0, 960, 540)
        self.video_compositor = QWidget(self.video)
        self.video_compositor.setGeometry(0, 0, 960, 540)
        self.resize(1200, 620)
        self.refreshed = 0

    def _timeline_is_blank_for_first_media(self):
        return False


@pytest.fixture
def probed(monkeypatch, tmp_path):
    """Probing answers at once with these results (by file name)."""
    answers = {}

    def probe(path, token):
        future = Future()
        future.set_result(answers[os.path.basename(str(path))])
        return future
    monkeypatch.setattr(timeline_file_drop, "probe", probe)
    return answers


def files(*paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    return mime


def send(widget, point, mime, *, drop=False):
    enter = QDragEnterEvent(point, Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, enter)
    move = QDragMoveEvent(point, Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, move)
    widget.grab()
    if not drop:
        return move
    event = QDropEvent(QPointF(point), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, event)
    return event


def test_files_over_the_timeline_show_the_lane_and_land_there(tmp_path, probed, monkeypatch):
    project = project_with_pool(tmp_path)
    page = Page(project)
    monkeypatch.setattr(timeline_file_drop, "_refresh_after", lambda *a: None)
    drop = timeline_file_drop.TimelineFileDrop(page)
    probed["card.png"] = result(tmp_path / "card.png", 5_000, width=200, height=100)
    probed["clip.mp4"] = result(tmp_path / "clip.mp4", 4_000, width=1280, height=720, sound=True)
    timeline = page.timeline
    rows = timeline._video_track_rects()
    seam = QPoint(round(timeline._time_to_x(20_000)), round(rows["V2"].top()) + 1)
    move = send(timeline, seam, files(tmp_path / "card.png", tmp_path / "clip.mp4"))
    preview = timeline._file_drop_preview
    assert move.isAccepted() and move.dropAction() == Qt.DropAction.CopyAction
    assert preview['lane'].kind == 'new' and preview['lane'].index == 2
    (a, b, _), (c, d, _) = preview['ghosts']
    assert abs(a - 20_000) <= 40 and (b - a, c, d - c) == (3_000, b, 4_000), "one after another, the lengths they get"
    assert '2 个文件' in preview['label']
    send(timeline, seam, files(tmp_path / "card.png", tmp_path / "clip.mp4"), drop=True)
    assert timeline._file_drop_preview is None
    order = [t.id for t in project.video_tracks]
    assert len(order) == 4 and [c.timeline_in_ms for c in project.video_tracks[2].clips] == [a, b]
    assert page.undo_stack.count() == 1
    page.undo_stack.undo()
    assert [t.id for t in project.video_tracks] == ["V1", "V2", "V3"]
    del drop


def test_a_sound_file_dropped_with_a_picture_does_not_push_the_picture_off_its_ghost(tmp_path, probed, monkeypatch):
    """2026-12-10 review: sound files in a drop went on one running time with the pictures, so a
    picture after a 6 s song landed 6 s later than its ghost -- here onto V3's clip at 12 s."""
    project = project_with_pool(tmp_path)
    page = Page(project)
    monkeypatch.setattr(timeline_file_drop, "_refresh_after", lambda *a: None)
    timeline_file_drop.TimelineFileDrop(page)
    probed["song.mp3"] = result(tmp_path / "song.mp3", 6_000, video=False, sound=True)
    probed["card.png"] = result(tmp_path / "card.png", 5_000, width=200, height=100)
    timeline = page.timeline
    rows = timeline._video_track_rects()
    point = QPoint(round(timeline._time_to_x(4_000)), round(rows["V3"].center().y()) - 3)
    mime = files(tmp_path / "song.mp3", tmp_path / "card.png")
    send(timeline, point, mime)
    preview = timeline._file_drop_preview
    assert preview['lane'].kind == 'track' and preview['lane'].track_id == 'V3', "V3 is free from 4 s to 9 s"
    (a, b, name), = preview['ghosts']
    assert name == "card.png" and abs(a - 4_000) <= 40 and b - a == 3_000
    send(timeline, point, mime, drop=True)
    v3 = next(t for t in project.video_tracks if t.id == "V3")
    assert [(c.timeline_in_ms, c.timeline_out_ms) for c in v3.clips] == [(a, b), (12_000, 17_000)]
    assert [t.id for t in project.video_tracks] == ["V1", "V2", "V3"] and page.undo_stack.count() == 1
    song = next(x.asset_id for x in project.media_pool if x.display_name == "song.mp3")
    assert (a, a + 6_000) in [(c.timeline_in_ms, c.timeline_out_ms) for t in project.audio_tracks for c in t.clips
                              if c.asset_id == song], "the song starts at the drop time too"


def test_a_file_that_is_not_media_says_so_and_is_not_dropped(tmp_path, probed):
    project = project_with_pool(tmp_path)
    page = Page(project)
    timeline_file_drop.TimelineFileDrop(page)
    timeline = page.timeline
    rows = timeline._video_track_rects()
    point = QPoint(round(timeline._time_to_x(20_000)), round(rows["V2"].center().y()))
    move = send(timeline, point, files(tmp_path / "notes.txt"))
    assert move.dropAction() == Qt.DropAction.IgnoreAction
    assert '不支持' in timeline._file_drop_preview['message'] and '不支持' in page.save_state.text()
    send(timeline, point, files(tmp_path / "notes.txt"), drop=True)
    assert page.undo_stack.count() == 0


def test_drags_made_inside_the_app_and_project_files_are_left_alone(tmp_path):
    project = project_with_pool(tmp_path)
    page = Page(project)
    timeline_file_drop.TimelineFileDrop(page)
    own = files(tmp_path / "card.png")
    own.setData('application/x-2byteasr-vault-file', b'x')
    assert timeline_file_drop.taken_here(page, own) is None
    (tmp_path / "a.srt").write_text("1", "utf-8")
    assert timeline_file_drop.taken_here(page, files(tmp_path / "card.png", tmp_path / "a.srt")) is None
    assert timeline_file_drop.taken_here(page, files(tmp_path / "card.png")) is not None


def test_a_file_over_the_picture_shows_the_hint_and_lands_centred_on_a_new_top_track(tmp_path, probed, monkeypatch):
    project = project_with_pool(tmp_path)
    page = Page(project)
    page.show()
    monkeypatch.setattr(timeline_file_drop, "_refresh_after", lambda *a: None)
    canvas = timeline_file_drop.CanvasFileDrop(page)
    probed["card.png"] = result(tmp_path / "card.png", 5_000, width=200, height=100)
    page.timeline.playhead_ms = 6_000
    point = QPoint(720, 162)                          # (.75, .3) of the 960x540 picture
    move = send(page.video, point, files(tmp_path / "card.png"))
    assert move.isAccepted() and canvas.hint.isVisible() and 'V4' in canvas.hint.text
    assert page.timeline._file_drop_preview['lane'].index == 3
    send(page.video, point, files(tmp_path / "card.png"), drop=True)
    assert not canvas.hint.isVisible()
    top = project.video_tracks[-1]
    assert len(project.video_tracks) == 4 and top.clips[0].timeline_in_ms == 6_000
    assert (round(top.clips[0].transform.position_x, 3), round(top.clips[0].transform.position_y, 3)) == (.75, .3)
    page.hide()


# ---------------------------------------------------------------- from 本工程素材 / the source monitor / 本机素材库

def source_drop_page(tmp_path, *, vault=False):
    """The page as the app builds it: the source drop, then (``vault``) 本机素材库's own drop after it."""
    from twobyteasr.studio.source_timeline_drop import SourceTimelineDrop
    project = project_with_pool(tmp_path)
    page = Page(project)
    page.source_timeline_drop = SourceTimelineDrop(page)
    if vault:
        from twobyteasr.studio import asset_vault_ui
        page.vault_drop = asset_vault_ui.VaultDrop(page, page.timeline)
    QApplication.processEvents()
    return page


def pool_mime(project, name, mode='video'):
    from twobyteasr.studio.studio_source_monitor import source_mime
    asset = next(a.asset_id for a in project.media_pool if a.display_name == name)
    return source_mime(project, SourceSelection.capture(project, asset, mode))


def test_a_pool_clip_dragged_between_two_lanes_gets_a_track_there(tmp_path):
    page = source_drop_page(tmp_path)
    project, timeline = page.project, page.timeline
    rows = timeline._video_track_rects()
    seam = QPoint(round(timeline._time_to_x(20_000)), round(rows["V2"].top()) + 1)
    mime = pool_mime(project, "mark.png")
    move = send(timeline, seam, mime)
    preview = timeline._file_drop_preview
    assert move.isAccepted() and move.dropAction() == Qt.DropAction.CopyAction
    assert preview['lane'].kind == 'new' and preview['lane'].index == 2 and preview['lane'].where == 'between'
    (a, b, name), = preview['ghosts']
    assert abs(a - 20_000) <= 40 and b - a == 3_000 and name == "mark.png"
    assert '在此插入新轨道 V4' in preview['label']
    overlay = page.source_timeline_drop.overlay
    assert overlay.placement['video_track_id'] == 'new' and overlay.placement['new_index'] == 2
    send(timeline, seam, mime, drop=True)
    assert timeline._file_drop_preview is None and page.undo_stack.count() == 1
    assert [t.id for t in project.video_tracks] == ["V1", "V2", "V4", "V3"]
    assert [c.timeline_in_ms for c in project.video_tracks[2].clips] == [a]
    page.undo_stack.undo()
    assert [t.id for t in project.video_tracks] == ["V1", "V2", "V3"]
    page.undo_stack.redo()
    assert [t.id for t in project.video_tracks] == ["V1", "V2", "V4", "V3"]


def test_a_pool_clip_joins_a_free_lane_and_goes_beside_a_taken_one(tmp_path):
    page = source_drop_page(tmp_path)
    project, timeline = page.project, page.timeline
    rows = timeline._video_track_rects()
    mime = pool_mime(project, "mark.png")
    free = QPoint(round(timeline._time_to_x(20_000)), round(rows["V2"].center().y()) - 3)
    send(timeline, free, mime)
    assert timeline._file_drop_preview['lane'] == lanes.LaneTarget('track', track_id='V2', index=2)
    taken = QPoint(round(timeline._time_to_x(3_000)), round(rows["V2"].center().y()) - 3)   # mark.png is there
    send(timeline, taken, mime)
    assert timeline._file_drop_preview['lane'].kind == 'new' and timeline._file_drop_preview['lane'].index == 2
    send(timeline, free, mime, drop=True)
    assert [len(t.clips) for t in project.video_tracks] == [1, 2, 1] and page.undo_stack.count() == 1


def test_under_the_main_picture_a_pool_clip_is_refused_with_the_reason(tmp_path):
    page = source_drop_page(tmp_path)
    timeline = page.timeline
    below = max(r.bottom() for r in timeline._audio_track_rects().values()) + 6
    point = QPoint(round(timeline._time_to_x(20_000)), round(below))
    mime = pool_mime(page.project, "mark.png")
    move = send(timeline, point, mime)
    assert move.dropAction() == Qt.DropAction.IgnoreAction
    assert timeline._file_drop_preview['message'] == lanes.MAIN_STAYS
    send(timeline, point, mime, drop=True)
    assert page.undo_stack.count() == 0 and lanes.MAIN_STAYS in page.save_state.text()


def identities(monkeypatch, answers):
    from twobyteasr.studio import timeline_file_drop as files_module

    def probe(path):
        future = Future()
        future.set_result(answers[os.path.basename(str(path))])
        return future
    monkeypatch.setattr(files_module, "identity_probe", probe)


def library_mime(path, marks=None):
    import json
    mime = QMimeData()
    mime.setData('application/x-2byteasr-vault-file', str(path).encode('utf8'))
    if marks:
        mime.setData('application/x-2byteasr-vault-range', json.dumps(marks).encode('utf8'))
    return mime


def test_a_library_file_is_taken_before_the_vault_drop_and_lands_between_lanes(tmp_path, monkeypatch):
    page = source_drop_page(tmp_path, vault=True)
    project, timeline = page.project, page.timeline
    identities(monkeypatch, {"card.png": dict(duration_ms=0, has_video=True, width=200, height=100, fingerprint="card")})
    rows = timeline._video_track_rects()
    seam = QPoint(round(timeline._time_to_x(20_000)), round(rows["V2"].top()) + 1)
    mime = library_mime(tmp_path / "card.png")
    move = send(timeline, seam, mime)
    preview = timeline._file_drop_preview
    assert move.isAccepted() and move.dropAction() == Qt.DropAction.CopyAction
    assert not page.vault_drop.line.isVisible(), "the old line-and-first-free-track preview is not shown"
    assert preview['lane'].kind == 'new' and preview['lane'].index == 2
    (a, b, name), = preview['ghosts']
    assert b - a == 3_000 and name == "card.png"                    # a library picture lasts 3 s
    pool = len(project.media_pool)
    send(timeline, seam, mime, drop=True)
    assert page.undo_stack.count() == 1 and len(project.media_pool) == pool + 1
    assert [t.id for t in project.video_tracks] == ["V1", "V2", "V4", "V3"]
    clip, = project.video_tracks[2].clips
    assert abs(clip.timeline_in_ms - 20_000) <= 40 and clip.timeline_out_ms - clip.timeline_in_ms == 3_000
    page.undo_stack.undo()
    assert [t.id for t in project.video_tracks] == ["V1", "V2", "V3"] and len(project.media_pool) == pool


def test_marked_sound_from_the_source_monitor_goes_to_an_audio_lane_of_its_own(tmp_path, monkeypatch):
    import wave
    page = source_drop_page(tmp_path, vault=True)
    project, timeline = page.project, page.timeline
    with wave.open(str(tmp_path / "ding.wav"), "wb") as sound:
        sound.setnchannels(1); sound.setsampwidth(2); sound.setframerate(8000)
        sound.writeframes(b"\0\0" * 16000)
    identities(monkeypatch, {"ding.wav": dict(duration_ms=2_000, has_video=False, has_audio=True, sample_rate=8000,
                                              channels=1, fingerprint="ding")})
    rows = timeline._video_track_rects()
    point = QPoint(round(timeline._time_to_x(20_000)), round(rows["V2"].top()) + 1)
    mime = library_mime(tmp_path / "ding.wav", dict(in_ms=200, out_ms=1200, mode='audio'))
    send(timeline, point, mime)
    assert timeline._file_drop_preview['lane'].kind == 'note'        # a new A lane, said at the bottom
    audio_before = len(project.audio_tracks)
    send(timeline, point, mime, drop=True)
    assert page.undo_stack.count() == 1 and len(project.audio_tracks) == audio_before + 1
    clip, = [c for t in project.audio_tracks for c in t.clips if c.source_in_ms == 200]
    assert clip.timeline_out_ms - clip.timeline_in_ms == 1_000 and abs(clip.timeline_in_ms - 20_000) <= 40
    assert [len(t.clips) for t in project.video_tracks] == [1, 1, 1]


@pytest.mark.parametrize("placed", [False, True])
def test_drop_journal_is_full_diff_and_does_not_borrow_the_live_sequence(tmp_path, placed):
    from twobyteasr.studio.history_drawer_ui import _capture, _diff, _changes
    from twobyteasr.studio.studio_media_drop import MediaDropCommand

    project = project_with_pool(tmp_path)
    project.studio_state.pop("selected_video_track_id", None)
    before = _capture(project)
    files = [result(tmp_path / "clip.mp4", 4000, video=True, sound=True)]
    command = (PlacedMediaDropCommand(project, files, 30000, new_track_index=2)
               if placed else MediaDropCommand(project, files, 30000, "V2"))
    assert not _diff(before, _capture(project))
    command.redo()
    after = _capture(project)
    delta = command.journal_delta(project, _changes)
    project.media_pool[-1].video_metadata["later"] = True
    assert delta == _diff(before, after)
    command.undo()
    assert not _diff(before, _capture(project))
    command.redo()
    assert not _diff(after, _capture(project))


@pytest.mark.parametrize("field", ["enabled", "locked", "muted", "soloed"])
def test_track_state_delta_round_trip(tmp_path, field):
    from twobyteasr.studio.history_drawer_ui import _capture, _diff, _changes
    from twobyteasr.timeline.studio_media_commands import TrackStateCommand
    from twobyteasr.timeline.studio_media_pool import set_video_track_state

    project = project_with_pool(tmp_path)
    project.video_tracks[0].locked = False
    project.studio_state["audio_solo_track_ids"] = ["V1", "A1", "V3"]
    before = _capture(project)
    command = TrackStateCommand(project, field, lambda p: set_video_track_state(
        p, "V1", **{field: field != "enabled"}))
    command.redo()
    after = _capture(project)
    assert sorted(command.journal_delta(project, _changes)) == sorted(_diff(before, after))
    command.undo()
    assert not _diff(before, _capture(project))
    command.redo()
    assert not _diff(after, _capture(project))


def test_media_pool_import_journal_matches_all_fields(tmp_path):
    from twobyteasr.studio.history_drawer_ui import _capture, _diff, _changes
    from twobyteasr.timeline.studio_media_commands import media_pool_import_command
    project = project_with_pool(tmp_path)
    before = _capture(project)
    command = media_pool_import_command(project, lambda p: add_media_asset(
        p, tmp_path / "card.png", duration_ms=5000, materialize_audio=False))
    command.redo()
    assert command.journal_delta(project, _changes) == _diff(before, _capture(project))
    command.undo()
    assert not _diff(before, _capture(project))


def test_drop_honours_configured_primary_instead_of_v1(tmp_path):
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    project = project_with_pool(tmp_path)
    project.studio_state["primary_video_track_id"] = "V2"
    before = sequence_of(project).to_dict()
    command = PlacedMediaDropCommand(project, [result(tmp_path / "clip.mp4", 4000)],
                                     31000, track_id="V2")
    assert sequence_of(project).to_dict() == before
    command.redo()
    assert sequence_of(project).segments[-1].id == clip_at(project, "V2", 31000).id
    command.undo()
    assert sequence_of(project).to_dict() == before


def test_picture_drop_fork_checkout_and_immediate_save(tmp_path):
    from twobyteasr.projects.studio_project import save_project, load_project
    from twobyteasr.studio.history_drawer_ui import HistoryStack, journal
    page = QWidget()
    project = page.project = project_with_pool(tmp_path)
    stack = page.undo_stack = HistoryStack(page)
    photo = result(tmp_path / "card.png", 5000, width=200, height=100)
    stack.push(PlacedMediaDropCommand(project, [photo], 14000, new_track_index=3))
    first = journal(project)["head"]
    stack.undo()
    stack.push(PlacedMediaDropCommand(project, [photo], 18000, new_track_index=3))
    second = journal(project)["head"]
    assert stack.checkout(first)
    assert clip_at(project, "V4", 14000).timeline_out_ms == 17000
    saved = save_project(project, tmp_path / "branch.2byteproj")
    page.project = load_project(saved)
    stack.clear()
    assert stack.checkout(second)
    assert clip_at(page.project, "V4", 18000).timeline_out_ms == 21000
    stack.undo()
    assert clip_at(page.project, "V4", 14000).timeline_out_ms == 17000
    page.close()


def test_pool_import_keeps_published_caption_rows(tmp_path):
    from twobyteasr.projects.document_read import published_root
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.studio_project import save_project, load_project
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    from twobyteasr.timeline.studio_media_commands import media_pool_import_command
    original = project_with_pool(tmp_path)
    original.cues = [StudioCue(f"cue{i}", i*250, i*250+150, "测试") for i in range(100)]
    ensure_independent_captions(original)
    project = load_project(save_project(original, tmp_path / 'managed.2byteproj'))
    bind_studio_reader(project)
    root = published_root(project)
    assert root is not None
    command = media_pool_import_command(project, lambda p: add_media_asset(
        p, tmp_path / "card.png", duration_ms=5000, materialize_audio=False))
    command.redo()
    assert published_root(project) is root
    command.undo()
    assert published_root(project) is root
