"""2026-12-10 source monitor (user): I / play / O centred under the picture with no frame inside a
frame, 音视频 / 仅视频 / 仅音频 centred under them, the picture or waveform resizable (and a little
smaller by default) with the size remembered, and sound dragged off the waveform onto an audio track.
Offscreen; the real-window check is ``scripts/verify_source_monitor_layout_headed.py``."""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from tests.test_studio_source_monitor_ui import page as workbench  # noqa: F401 - fixture
from twobyteasr.studio import source_view_size, studio_source_monitor
from twobyteasr.timeline.source_selection import SOURCE_MIME, SourceInsertCommand, SourceSelection


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def default_sizes():
    """Every test starts (and leaves the settings file) with no preview size chosen."""
    for kind in ("video", "audio"):
        source_view_size.save_size(kind, None)
    yield
    for kind in ("video", "audio"):
        source_view_size.save_size(kind, None)


def _asset(page, name):
    return next(a for a in page.project.media_pool if a.display_name == name)


def _open(page, monkeypatch, name="clip.mp4"):
    monitor = page.source_monitor
    monkeypatch.setattr(monitor, "_load_current", lambda: None)
    asset = _asset(page, name)
    if name == "clip.mp4":
        asset.video_metadata.update(width=1280, height=720, fps=25, has_video=True)
    monitor.view_sizes.clear()
    studio_source_monitor.open_source_monitor(page, asset.asset_id)
    QApplication.processEvents()
    if name == "song.wav":
        x = np.linspace(0, 6, 4000)
        loud = .2 + .7 * np.abs(np.sin(x * 2))
        monitor.peaks = np.stack([-loud, loud], axis=1).astype(np.float32)
    QApplication.processEvents()
    return monitor, asset


def _mouse(widget, kind, point, buttons):
    point = QPointF(point)
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    QApplication.sendEvent(widget, QMouseEvent(kind, point, QPointF(widget.mapToGlobal(point.toPoint())),
                                               button, buttons, Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()


def _drag(widget, start, dx, dy):
    """A press at ``start`` moved by ``dx``, ``dy`` on the screen (the widget may move meanwhile, as
    the grip does under a preview that shrinks)."""
    origin = QPointF(widget.mapToGlobal(QPointF(start).toPoint()))

    def send(kind, step, buttons):
        point = origin + QPointF(dx * step / 4, dy * step / 4)
        button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
        QApplication.sendEvent(widget, QMouseEvent(kind, widget.mapFromGlobal(point), point, button, buttons,
                                                   Qt.KeyboardModifier.NoModifier))
        QApplication.processEvents()
    send(QEvent.Type.MouseButtonPress, 0, Qt.MouseButton.LeftButton)
    for step in range(1, 5):
        send(QEvent.Type.MouseMove, step, Qt.MouseButton.LeftButton)
    send(QEvent.Type.MouseButtonRelease, 4, Qt.MouseButton.NoButton)


def _centre_x(monitor, widget):
    return widget.mapTo(monitor, QPoint(0, 0)).x() + widget.width() / 2


def _column(page, width):
    splitter = page.upper_splitter
    sizes = splitter.sizes()
    splitter.setSizes([width, sum(sizes) - width - sizes[2], sizes[2]])
    QApplication.processEvents()


# ---------------------------------------------------------------- centred, no frame inside a frame
@pytest.mark.parametrize("column", [380, 520, 760])
def test_transport_and_the_three_ways_of_adding_are_centred(app, workbench, monkeypatch, column):
    monitor, _asset_ = _open(workbench, monkeypatch)
    _column(workbench, column)
    monitor.set_boundary("in_ms", 500); monitor.set_boundary("out_ms", 2500)
    QApplication.processEvents()
    middle = monitor.width() / 2
    play, point_in, point_out = monitor.play_button, monitor.point_buttons["in_ms"], monitor.point_buttons["out_ms"]
    assert monitor.transport_width() <= monitor.width() - 16, (monitor.width(), monitor.tier)
    assert abs(_centre_x(monitor, play) - middle) <= 2
    left = point_in.mapTo(monitor, QPoint(0, 0)).x()
    right = point_out.mapTo(monitor, QPoint(0, 0)).x() + point_out.width()
    assert abs((left + right) / 2 - middle) <= 2
    assert abs(_centre_x(monitor, monitor.mode_segment) - middle) <= 2
    assert abs(_centre_x(monitor, monitor.visual) - middle) <= 2
    # The three ways of adding sit under the transport, in one row.
    tops = {monitor.mode_buttons[key].mapTo(monitor, QPoint(0, 0)).y() for key in ("av", "video", "audio")}
    assert len(tops) == 1 and min(tops) >= play.mapTo(monitor, QPoint(0, 0)).y() + play.height()
    # I and O: single round buttons beside play (0-8 px), nothing framed inside them.
    for button in (point_in, point_out):
        assert button.width() == button.height() <= play.width() and not button.findChildren(type(monitor.title))
    assert 0 <= play.mapTo(monitor, QPoint(0, 0)).x() - (left + point_in.width()) <= 8
    assert 0 <= point_out.mapTo(monitor, QPoint(0, 0)).x() - (play.mapTo(monitor, QPoint(0, 0)).x() + play.width()) <= 8


def test_a_click_on_a_point_timecode_goes_to_that_point(app, workbench, monkeypatch):
    monitor, _asset_ = _open(workbench, monkeypatch)
    _column(workbench, 760)
    monitor.set_boundary("in_ms", 1200); monitor.set_boundary("out_ms", 3000)
    assert monitor.tier in ("full", "medium") and monitor.out_edit.isVisible()
    _mouse(monitor.out_edit, QEvent.Type.MouseButtonPress, monitor.out_edit.rect().center(), Qt.MouseButton.LeftButton)
    _mouse(monitor.out_edit, QEvent.Type.MouseButtonRelease, monitor.out_edit.rect().center(), Qt.MouseButton.NoButton)
    assert monitor.position_ms == 3000 and monitor.range_ms() == (1200, 3000) and monitor.out_edit.isReadOnly()


# ---------------------------------------------------------------- the preview's size
def _bottom_room(monitor):
    """The height under the message line, which closes the panel."""
    return monitor.height() - 1 - monitor.status.geometry().bottom()


@pytest.mark.parametrize("column, height, lane_shown", [(380, 980, False), (380, 1300, True), (520, 980, False), (900, 980, False)])
def test_the_preview_fills_the_panel_by_default(app, workbench, monkeypatch, column, height, lane_shown):
    """2026-12-17 (user: far too much empty room, it should fill by default)."""
    monitor, asset = _open(workbench, monkeypatch)
    workbench.resize(1500, height); QApplication.processEvents()
    _column(workbench, column)
    assert monitor.sound_lane.isVisible() == lane_shown, (monitor.size(), monitor.view_room(), monitor.view_plan())
    row, visual, bezel = monitor.picture_row, monitor.visual, studio_source_monitor.SourcePictureRow.BEZEL
    assert abs(visual.width() / visual.height() - 16 / 9) < .02
    touches = visual.width() >= row.width() - 2 * bezel - 1, visual.height() >= row.height() - 2 * bezel - 1
    assert any(touches), (visual.size(), row.size())
    assert 0 <= _bottom_room(monitor) <= 4                  # nothing empty under the controls
    # Room a wide picture cannot use shows the source's sound, not emptiness.
    lane = monitor.sound_lane
    if lane.isVisible():
        assert all(touches) and lane.height() >= monitor.LANE_MIN
        assert lane.geometry().top() - monitor.size_grip.geometry().bottom() <= 8
        assert monitor.content.geometry().top() - lane.geometry().bottom() <= 8
    else:
        assert monitor.content.geometry().top() - monitor.size_grip.geometry().bottom() <= 8
    _open(workbench, monkeypatch, "song.wav")
    assert monitor.view_kind() == "audio" and not lane.isVisible()
    assert (visual.width(), visual.height()) == (row.width() - 2 * bezel, row.height() - 2 * bezel)
    assert 0 <= _bottom_room(monitor) <= 4


def test_a_silent_picture_gets_the_whole_stage(app, workbench, monkeypatch):
    monitor, asset = _open(workbench, monkeypatch)
    asset.audio_metadata["has_audio"] = False
    monitor._fit_picture(); _column(workbench, 380)
    assert not monitor.sound_lane.isVisible() and 0 <= _bottom_room(monitor) <= 4
    assert monitor.content.geometry().top() - monitor.size_grip.geometry().bottom() <= 8


def test_a_message_does_not_move_the_preview(app, workbench, monkeypatch):
    monitor, _asset_ = _open(workbench, monkeypatch)
    monitor.status.setText(""); QApplication.processEvents()
    before = monitor.picture_row.geometry(), monitor.content.geometry()
    monitor.status.setText("已设出点"); QApplication.processEvents()
    assert (monitor.picture_row.geometry(), monitor.content.geometry()) == before


def test_one_time_is_at_one_place_in_the_picture_the_lane_and_the_bar(app, workbench, monkeypatch):
    monitor, _asset_ = _open(workbench, monkeypatch)
    workbench.resize(1500, 1300); QApplication.processEvents()
    _column(workbench, 380)
    for waves, shown in ((False, monitor.sound_lane), (True, monitor.waveform)):
        monitor.wave_view.setChecked(waves); QApplication.processEvents()
        assert shown.isVisible()
        for at in (0, monitor.asset.duration_ms // 2, monitor.asset.duration_ms):
            places = [w.mapTo(monitor, QPoint(0, 0)).x() + w.x_for(at) for w in (shown, monitor.ruler)]
            assert abs(places[0] - places[1]) <= 1.01, (waves, at, places)
    monitor.wave_view.setChecked(False)


def test_the_grip_resizes_each_kind_and_the_size_is_kept(app, workbench, monkeypatch):
    from twobyteasr.studio.subtitle_navigation import save_center_preference
    save_center_preference(True)                       # another Studio preference must survive
    monitor, _asset_ = _open(workbench, monkeypatch)
    _column(workbench, 520)
    grip, visual, row = monitor.size_grip, monitor.visual, monitor.picture_row
    start, bezel = visual.height(), studio_source_monitor.SourcePictureRow.BEZEL
    middle = QPointF(grip.width() / 2, grip.height() / 2)
    _drag(grip, middle, 0, -60)
    assert abs(visual.height() - (start - 60)) <= 2 and abs(visual.width() / visual.height() - 16 / 9) < .03
    assert row.height() == visual.height() + 2 * bezel and grip.geometry().top() == row.geometry().bottom() + 1
    assert source_view_size.saved_sizes() == {"video": {"height": visual.height()}}
    # The right end of the grip narrows the picture (and so, keeping its shape, makes it shorter).
    narrow = visual.width()
    _drag(grip, grip.corner_rects()[1].center(), -30, 0)
    assert abs(visual.width() - (narrow - 60)) <= 3 and abs(visual.width() / visual.height() - 16 / 9) < .03
    video = visual.height()
    # The waveform keeps its own height and width.
    _open(workbench, monkeypatch, "song.wav")
    monitor.view_sizes.update(source_view_size.saved_sizes())
    monitor._fit_picture(); QApplication.processEvents()
    full = row.width() - 2 * bezel
    assert visual.width() == full
    _drag(grip, middle, 0, -40)
    _drag(grip, grip.corner_rects()[1].center(), -50, 0)
    assert abs(visual.width() - (full - 100)) <= 3
    saved = source_view_size.saved_sizes()
    assert saved["audio"] == {"height": visual.height(), "width": visual.width()} and saved["video"] == {"height": video}
    # The edge of a narrow waveform drags its width as well.
    edge = QPointF(visual.geometry().right() + 3, row.height() / 2)
    assert row.edge_at(edge.x()) == 1
    before = visual.width()
    _drag(row, edge, 20, 0)
    assert abs(visual.width() - (before + 40)) <= 3
    # What was chosen is read back by a monitor built later, other preferences untouched.
    later = studio_source_monitor.StudioSourceMonitor(workbench)
    try:
        assert later.view_sizes == source_view_size.saved_sizes()
    finally:
        later.shutdown(); later.deleteLater()
    from twobyteasr.projects.studio_project import studio_settings_path
    payload = json.loads(studio_settings_path().read_text("utf-8"))
    assert payload["studio_preferences"]["playhead_centered"] is True
    # A double-click puts this kind back to its default and forgets it.
    for kind, buttons in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                          (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton),
                          (QEvent.Type.MouseButtonDblClick, Qt.MouseButton.LeftButton),
                          (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        _mouse(grip, kind, middle, buttons)
    assert visual.width() == full and "audio" not in source_view_size.saved_sizes()
    assert source_view_size.saved_sizes()["video"] == {"height": video}
    # Dragged back to all the room there is, it fills again and nothing is kept.
    _open(workbench, monkeypatch)
    monitor.view_sizes.update(source_view_size.saved_sizes()); monitor._fit_picture(); QApplication.processEvents()
    _drag(grip, middle, 0, 600)
    assert abs(visual.height() - start) <= 1 and "video" not in source_view_size.saved_sizes()


def test_size_rules():
    box = source_view_size.box
    # A picture keeps its shape: as large as the room, or the chosen height.
    assert box("video", 16 / 9, 400, 1000, None) == (400, 225)
    assert box("video", 16 / 9, 400, 168, None) == (299, 168)
    assert box("video", 9 / 16, 400, 1000, None) == (400, 711)
    assert box("video", 16 / 9, 400, 1000, {"height": 120}) == (213, 120)
    assert box("video", 16 / 9, 400, 100, {"height": 300}) == (178, 100)
    assert box("video", 9 / 16, 400, 1000, {"height": 300}) == (169, 300)
    # A waveform: all the room, or its own height and width (never more than the room).
    assert box("audio", 1.7, 400, 1000, None) == (400, 1000)
    assert box("audio", 1.7, 400, 1000, {"height": 200, "width": 300}) == (300, 200)
    assert box("audio", 1.7, 250, 1000, {"height": 200, "width": 300}) == (250, 200)
    resized = source_view_size.resized
    assert resized("audio", 1.7, (300, 150), 10, 20, 0, 500) == {"height": 170}
    assert resized("audio", 1.7, (300, 150), -10, 0, 1, 500) == {"height": 150, "width": 280}
    assert resized("audio", 1.7, (300, 150), -10, 0, -1, 500) == {"height": 150, "width": 320}
    assert resized("audio", 1.7, (300, 150), 400, 0, 1, 500)["width"] == 500
    assert resized("video", 2., (300, 150), 10, 0, 1, 500) == {"height": 160}
    assert resized("video", 2., (300, 150), 0, -500, 0, 500) == {"height": source_view_size.MIN_HEIGHT}
    # Only sensible numbers are read back.
    assert source_view_size.sizes_from({source_view_size.KEY: {
        "video": {"height": True, "fill": 1}, "audio": {"height": "200", "width": 50, "fill": 1},
        "other": {"height": 200, "fill": 1}}}) == {}
    assert source_view_size.sizes_from({source_view_size.KEY: {"audio": {"height": 200, "width": 9000, "fill": 1}}}) == \
        {"audio": {"height": 200}}
    # A size dragged against the small default of before 2026-12-17 does not keep the preview small.
    assert source_view_size.sizes_from({source_view_size.KEY: {"video": {"height": 210}}}) == {}
    source_view_size.save_size("audio", {"height": 180, "width": 260})
    source_view_size.save_size("video", {"height": 140})
    assert source_view_size.saved_sizes() == {"audio": {"height": 180, "width": 260}, "video": {"height": 140}}
    source_view_size.save_size("audio", None); source_view_size.save_size("video", None)
    from twobyteasr.projects.studio_project import studio_settings_path
    payload = json.loads(studio_settings_path().read_text("utf-8"))
    assert source_view_size.KEY not in payload.get("studio_preferences", {})


# ---------------------------------------------------------------- the waveform
class _Recorder:
    made = []

    def __init__(self, owner):
        self.owner, self.mime = owner, None
        _Recorder.made.append(self)

    def setMimeData(self, mime):
        self.mime = mime

    def exec(self, *_args):
        return Qt.DropAction.CopyAction


def _drop(page, mime, point):
    timeline = page.timeline
    options = Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    events = (QDragEnterEvent(point, *options), QDragMoveEvent(point, *options), QDropEvent(QPointF(point), *options))
    for event in events:
        QApplication.sendEvent(timeline, event)
    QApplication.processEvents()
    return all(event.isAccepted() for event in events)


def _lane_point(page, track_id, ms):
    timeline = page.timeline
    row = timeline._audio_track_rects()[track_id]
    return QPoint(round(timeline._time_to_x(ms)) + 2, round(row.center().y()))


def test_pulling_the_waveform_down_drags_its_sound_onto_the_lane_under_the_pointer(app, workbench, monkeypatch):
    song = _asset(workbench, "song.wav")
    known = {t.id for t in workbench.project.audio_tracks}
    SourceInsertCommand(workbench.project, SourceSelection(song.asset_id, 0, 2000, "audio"), 20_000, "new", "new").redo()
    workbench.timeline.update(); QApplication.processEvents()
    lane = next(t.id for t in workbench.project.audio_tracks if t.id not in known)
    monitor, _asset_ = _open(workbench, monkeypatch, "song.wav")
    monitor.set_boundary("in_ms", 1000); monitor.set_boundary("out_ms", 4000)
    _Recorder.made = []
    monkeypatch.setattr(studio_source_monitor, "QDrag", _Recorder)
    wave = monitor.waveform
    centre = QPointF(wave.width() / 2, wave.height() / 2)
    # Sideways it scrubs, as before.
    _drag(wave, centre, 40, 4)
    assert _Recorder.made == [] and monitor.position_ms > 3000
    # Pulled down past twice the drag distance: one drag of the sound and its range.
    _drag(wave, centre, 4, 3 * QApplication.startDragDistance())
    assert len(_Recorder.made) == 1 and _Recorder.made[0].owner is wave and monitor.mode == "audio"
    payload = json.loads(bytes(_Recorder.made[0].mime.data(SOURCE_MIME)))
    assert (payload["mode"], payload["source_in_ms"], payload["source_out_ms"]) == ("audio", 1000, 4000)
    # Let go over the A lane at 6 s: it lands there, one undo step.
    before = workbench.undo_stack.index()
    assert _drop(workbench, _Recorder.made[0].mime, _lane_point(workbench, lane, 6000))
    added = [c for c in next(t for t in workbench.project.audio_tracks if t.id == lane).clips if c.timeline_in_ms < 20_000]
    assert len(added) == 1 and abs(added[0].timeline_in_ms - 6000) < 400
    assert (added[0].source_in_ms, added[0].timeline_out_ms - added[0].timeline_in_ms) == (1000, 3000)
    assert workbench.undo_stack.index() == before + 1
    workbench.undo_stack.undo()
    assert [c.timeline_in_ms for c in next(t for t in workbench.project.audio_tracks if t.id == lane).clips] == [20_000]


def test_a_clip_with_sound_in_waveform_view_drags_its_sound_only(app, workbench, monkeypatch):
    monitor, _asset_ = _open(workbench, monkeypatch)
    monitor.wave_view.setChecked(True); QApplication.processEvents()
    assert monitor.view_kind() == "audio"
    _Recorder.made = []
    monkeypatch.setattr(studio_source_monitor, "QDrag", _Recorder)
    wave = monitor.waveform
    _drag(wave, QPointF(wave.width() / 3, wave.height() / 2), 0, -3 * QApplication.startDragDistance())
    assert len(_Recorder.made) == 1
    assert json.loads(bytes(_Recorder.made[0].mime.data(SOURCE_MIME)))["mode"] == "audio"
    monitor.wave_view.setChecked(False)


def test_sound_from_the_media_pool_lands_on_an_audio_lane(app, workbench):
    from twobyteasr.studio.studio_source_monitor import source_mime
    song = _asset(workbench, "song.wav")
    mime = source_mime(workbench.project, SourceSelection.capture(workbench.project, song.asset_id))
    timeline = workbench.timeline
    pictures = sum(len(t.clips) for t in workbench.project.video_tracks)
    sounds = sum(len(t.clips) for t in workbench.project.audio_tracks)
    row = timeline._video_track_rects()["V2"]
    assert _drop(workbench, mime, QPoint(round(timeline._time_to_x(4000)) + 2, round(row.center().y())))
    assert sum(len(t.clips) for t in workbench.project.video_tracks) == pictures
    assert sum(len(t.clips) for t in workbench.project.audio_tracks) == sounds + 1
    workbench.undo_stack.undo()


def test_the_waveform_is_drawn_once_per_size_and_window(app, workbench, monkeypatch):
    monitor, _asset_ = _open(workbench, monkeypatch, "song.wav")
    wave = monitor.waveform
    wave.repaint()
    first = wave._wave_pixmap
    assert first is not None and not first.isNull()
    wave.repaint(); monitor.seek(2500); wave.repaint()
    assert wave._wave_pixmap is first                     # the playhead moving does not draw it again
    image = first.toImage()
    middle = round(image.width() / 2)
    assert any(image.pixelColor(middle, y).alpha() > 0 for y in range(image.height()))
    monitor.peaks = monitor.peaks.copy(); wave.repaint()
    assert wave._wave_pixmap is not first                 # a new window of peaks is drawn again
    second = wave._wave_pixmap
    monitor.view_sizes["audio"] = {"height": 220}
    monitor.picture_row.updateGeometry(); monitor.layout().activate(); monitor._fit_picture(); wave.repaint()
    assert wave._wave_pixmap is not second


# ---------------------------------------------------------------- J / K / L
class _Player:
    running = True

    def __init__(self):
        self.calls = []

    def post_set_paused(self, value): self.calls.append(("paused", value))
    def post_set_speed(self, value): self.calls.append(("speed", value))
    def post_seek(self, *args, **kwargs): self.calls.append(("seek", args))
    def __getattr__(self, name): return lambda *args, **kwargs: None


@pytest.fixture
def player(workbench, monkeypatch):
    monitor, _asset_ = _open(workbench, monkeypatch)
    player = _Player()
    monitor.timer.stop()
    real, monitor.controller, monitor.loading = monitor.controller, player, False
    workbench.window().activateWindow(); QApplication.processEvents()
    assert monitor.isActiveWindow()
    shuttled = []
    monkeypatch.setattr(workbench.editor_shuttle, "run", shuttled.append)
    player.shuttled = shuttled
    yield player
    monitor.pause()
    monitor.controller = real


def test_l_speeds_up_the_source_and_not_the_timeline(app, workbench, player, monkeypatch):
    """User, 2026-12-17: with a source playing, L sped up the video on the timeline."""
    monitor = workbench.source_monitor
    monkeypatch.setattr(monitor, "owns_focus", lambda: True)
    for rate in (1, 2, 4, 8, 8):
        workbench._dispatch_shortcut_sequence("L")
        assert monitor.shuttle_rate == rate and player.calls[-1] == ("speed", rate) and not monitor.paused
    workbench._dispatch_shortcut_sequence("K")
    assert monitor.paused and monitor.shuttle_rate == 0 and ("speed", 1) in player.calls[-2:]
    monitor.seek(2000)
    workbench._dispatch_shortcut_sequence("J")
    assert monitor.shuttle_rate == -1 and monitor.paused and monitor.reverse_timer.isActive()
    workbench._dispatch_shortcut_sequence("J")
    assert monitor.shuttle_rate == -2
    start, since = monitor._reverse_from
    monitor._reverse_from = start, since - .5          # half a second later, at 2×
    monitor._reverse_step()
    assert 0 <= start - 1000 - monitor.position_ms <= 200
    workbench._dispatch_shortcut_sequence("Space")
    assert monitor.shuttle_rate == 0 and not monitor.reverse_timer.isActive()
    assert player.shuttled == []


def test_l_follows_what_plays_not_only_the_focus(app, workbench, player, monkeypatch):
    monitor = workbench.source_monitor
    monkeypatch.setattr(monitor, "owns_focus", lambda: False)
    workbench._dispatch_shortcut_sequence("L")
    assert len(player.shuttled) == 1 and monitor.shuttle_rate == 0     # nothing plays here: the timeline's key
    monitor.paused = False
    workbench._dispatch_shortcut_sequence("L")
    assert len(player.shuttled) == 1 and monitor.shuttle_rate == 2
