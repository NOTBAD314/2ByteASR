"""2026-12-08 source monitor rework (user): no thumbnail strip, a scrub bar with a solid I–O band,
入点 / 出点 in the transport row, the picture itself drags into the timeline, the picture whole and
large, and 兔白 never masked against the panel. Offscreen; the real-window proof lives in tmp/."""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QLayout, QWidget

from tests.test_studio_source_monitor_ui import _lane_point, page as workbench  # noqa: F401 - fixture
from twobyteasr.studio import studio_source_monitor
from twobyteasr.timeline.source_selection import SOURCE_MIME


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _clip(page):
    return next(a for a in page.project.media_pool if a.display_name == "clip.mp4")


def _open(page, monkeypatch, *, width=1280, height=720):
    monitor = page.source_monitor
    monkeypatch.setattr(monitor, "_load_current", lambda: None)
    asset = _clip(page)
    asset.video_metadata.update(width=width, height=height, fps=25, has_video=True)
    studio_source_monitor.open_source_monitor(page, asset.asset_id)
    QApplication.processEvents()
    return monitor, asset


def _layout_widgets(layout):
    found = []
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item.widget() is not None:
            found.append(item.widget())
        elif isinstance(item.layout(), QLayout):
            found.extend(_layout_widgets(item.layout()))
    return found


class _Recorder:
    """Stands in for QDrag: keeps the payload instead of running the OS drag loop."""
    made = []

    def __init__(self, owner):
        self.owner = owner
        self.mime = None
        _Recorder.made.append(self)

    def setMimeData(self, mime):
        self.mime = mime

    def exec(self, _operation):
        return Qt.DropAction.CopyAction


def _payload(drag):
    return json.loads(bytes(drag.mime.data(SOURCE_MIME)))


def _mouse(widget, kind, x, y, button, buttons):
    pos = QPointF(x, y)
    QApplication.sendEvent(widget, QMouseEvent(kind, pos, QPointF(widget.mapToGlobal(pos.toPoint())),
                                               button, buttons, Qt.KeyboardModifier.NoModifier))


def test_no_thumbnail_work_is_started(app, workbench, monkeypatch):
    from twobyteasr.studio import video_filmstrip
    built = []
    real = video_filmstrip.FilmstripCache

    class Watch(real):
        def __init__(self, *args, **kwargs):
            built.append(args)
            super().__init__(*args, **kwargs)
    monkeypatch.setattr(video_filmstrip, "FilmstripCache", Watch)
    monitor, _asset = _open(workbench, monkeypatch)
    for size in ((900, 900), (420, 700), (1200, 800)):
        workbench.resize(*size); QApplication.processEvents()
    monitor.hide(); monitor.show(); monitor._zoom_changed(); QApplication.processEvents()
    assert not built
    assert not any(hasattr(monitor, name) for name in ("strip_cache", "strip_times", "_publish_strip"))


def test_band_follows_the_in_and_out_points(app, workbench, monkeypatch):
    monitor, asset = _open(workbench, monkeypatch)
    ruler = monitor.ruler
    track = ruler.track_rect()
    assert not ruler.range_is_set() and ruler.band_rect() == track.intersected(ruler.band_rect())
    assert abs(ruler.band_rect().width() - (ruler.x_for(asset.duration_ms) - ruler.x_for(0))) < 1
    monitor.set_boundary("in_ms", 1000); monitor.set_boundary("out_ms", 3000)
    band = ruler.band_rect()
    assert ruler.range_is_set()
    assert abs(band.left() - ruler.x_for(1000)) < .01 and abs(band.right() - ruler.x_for(3000)) < .01
    assert band.top() == track.top() and band.height() == track.height()
    tabs = ruler.tab_rects()
    assert tabs["in_ms"].left() == pytest.approx(band.left()) and tabs["out_ms"].right() == pytest.approx(band.right())
    # Dragging the O handle by its tab moves the out point and keeps it under the pointer.
    grab = tabs["out_ms"].center()
    _mouse(ruler, QEvent.Type.MouseButtonPress, grab.x(), grab.y(), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    target = ruler.x_for(3520) - (ruler.x_for(3000) - grab.x())
    _mouse(ruler, QEvent.Type.MouseMove, target, grab.y(), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    _mouse(ruler, QEvent.Type.MouseButtonRelease, target, grab.y(), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
    assert abs(monitor.range_ms()[1] - 3520) <= 40 and monitor.range_ms()[0] == 1000
    assert abs(ruler.band_rect().right() - ruler.x_for(monitor.range_ms()[1])) < .01
    # A plain press elsewhere on the bar seeks and leaves the range alone.
    _mouse(ruler, QEvent.Type.MouseButtonPress, ruler.x_for(200), track.center().y(), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    _mouse(ruler, QEvent.Type.MouseButtonRelease, ruler.x_for(200), track.center().y(), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
    assert abs(monitor.position_ms - 200) <= 40 and monitor.range_ms()[0] == 1000
    monitor.clear_range()
    assert not ruler.range_is_set()


def test_point_buttons_live_in_the_transport_row(app, workbench, monkeypatch):
    monitor, _asset = _open(workbench, monkeypatch)
    row = _layout_widgets(monitor.transport_layout)
    for widget in (monitor.time_edit, *monitor.transport_buttons, *monitor.point_buttons.values()):
        assert widget in row
    # 2026-12-10 (user): one round button each with its letter, the timecode beside it (it was a
    # badge inside a pill -- a frame inside a frame).
    assert [monitor.point_buttons[k].text() for k in ("in_ms", "out_ms")] == ["I", "O"]
    assert not monitor.point_buttons["in_ms"].findChildren(QWidget)
    assert row.index(monitor.in_edit) < row.index(monitor.point_buttons["in_ms"])
    assert row.index(monitor.out_edit) > row.index(monitor.point_buttons["out_ms"])
    # Order: the I pill left of the transport, the O pill right of it.
    xs = {name: row.index(widget) for name, widget in (("in", monitor.point_buttons["in_ms"]),
                                                       ("play", monitor.play_button), ("out", monitor.point_buttons["out_ms"]))}
    assert xs["in"] < xs["play"] < xs["out"]
    monitor.seek(1200); monitor.point_buttons["in_ms"].click()
    monitor.seek(2600); monitor.point_buttons["out_ms"].click()
    assert monitor.range_ms() == (1200, 2600)
    assert monitor.in_edit.text().endswith("01.200") and monitor.out_edit.text().endswith("02.600")
    assert "00:00:01.200" in monitor.point_buttons["in_ms"].toolTip()
    monitor.nudge_buttons["in_ms", 1].click(); monitor.nudge_buttons["out_ms", -1].click()
    assert monitor.range_ms() == (1240, 2560)
    monkeypatch.setattr(monitor, "owns_focus", lambda: True)
    monitor.setFocus(); monitor.seek(800)
    assert monitor.dispatch("I") and monitor.range_ms()[0] == 800
    monitor.seek(3000)
    assert monitor.dispatch("O") and monitor.range_ms()[1] == 3000
    # The old point cards are gone: nothing else in the desk carries the points.
    assert not hasattr(monitor, "range_card") and not hasattr(monitor, "add_heading")


@pytest.mark.parametrize("width", [1400, 800, 640, 420, 300])
def test_transport_row_fits_at_each_width(app, workbench, monkeypatch, width):
    monitor, _asset = _open(workbench, monkeypatch)
    monitor.set_boundary("in_ms", 500); monitor.set_boundary("out_ms", 2500)
    # The page pins the column's width; the arrangement only reads it.
    monkeypatch.setattr(monitor, "width", lambda: width)
    monitor._tier_widths = None; monitor._arrange()
    widths = monitor._tier_widths
    assert widths["full"] > widths["medium"] > widths["tight"]
    room = width - 16
    expected = next((tier for tier in monitor.TIERS if widths[tier] <= room), "tight")
    assert monitor.tier == expected
    assert monitor.narrow == (room < widths["tight"]) and monitor.volume.isHidden() == monitor.narrow
    button = monitor.point_buttons["in_ms"]
    assert not button.isHidden() and not monitor.point_buttons["out_ms"].isHidden()
    assert button.editor.isHidden() == (expected == "tight")
    assert monitor.nudge_buttons["in_ms", 1].isHidden() == (expected != "full")
    # A tier's width keeps I / play / O in the middle (the middle plus twice the wider side).
    assert monitor.transport_width() <= room or width < 320


def test_picture_drag_carries_what_av_carries_and_inserts_the_range(app, workbench, monkeypatch):
    monitor, asset = _open(workbench, monkeypatch)
    monitor.set_boundary("in_ms", 480); monitor.set_boundary("out_ms", 2480)   # on the 25 fps frame grid
    _Recorder.made = []
    monkeypatch.setattr(studio_source_monitor, "QDrag", _Recorder)
    monitor.start_drag(monitor.mode_buttons["av"], "av")
    surface = monitor.surface
    distance = QApplication.startDragDistance()
    _mouse(surface, QEvent.Type.MouseButtonPress, 30, 30, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    _mouse(surface, QEvent.Type.MouseMove, 30 + distance + 3, 34, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    _mouse(surface, QEvent.Type.MouseButtonRelease, 30 + distance + 3, 34, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
    assert len(_Recorder.made) == 2 and _Recorder.made[1].owner is surface
    assert _payload(_Recorder.made[0]) == _payload(_Recorder.made[1])
    assert _payload(_Recorder.made[1])["source_in_ms"] == 480 and _payload(_Recorder.made[1])["source_out_ms"] == 2480
    assert monitor.mode == "av" and monitor.mode_buttons["av"].isChecked()

    def drop(mime, ms, track="V2"):
        timeline = workbench.timeline
        point = timeline.mapFrom(workbench, _lane_point(workbench, "video", track, ms))
        options = Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        events = (QDragEnterEvent(point, *options), QDragMoveEvent(point, *options), QDropEvent(QPointF(point), *options))
        for event in events:
            QApplication.sendEvent(timeline, event)
        return all(event.isAccepted() for event in events)

    before = workbench.undo_stack.index()
    assert drop(_Recorder.made[1].mime, 9000)
    pictures = [c for t in workbench.project.video_tracks for c in t.clips if c.asset_id == asset.asset_id]
    sounds = [c for t in workbench.project.audio_tracks for c in t.clips if c.asset_id == asset.asset_id]
    assert workbench.undo_stack.index() == before + 1 and len(pictures) == 1 and len(sounds) == 1
    clip = pictures[0]
    assert (clip.source_in_ms, clip.timeline_out_ms - clip.timeline_in_ms) == (480, 2000)
    assert abs(clip.timeline_in_ms - 9000) < 400
    workbench.undo_stack.undo()
    assert not [c for t in workbench.project.video_tracks for c in t.clips if c.asset_id == asset.asset_id]
    # No range set: the whole source goes in.
    monitor.clear_range()
    _mouse(surface, QEvent.Type.MouseButtonPress, 30, 30, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    _mouse(surface, QEvent.Type.MouseMove, 30, 30 + distance + 3, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    whole = _payload(_Recorder.made[-1])
    assert (whole["source_in_ms"], whole["source_out_ms"], whole["mode"]) == (0, asset.duration_ms, "av")


def test_a_click_on_the_picture_does_not_start_a_drag(app, workbench, monkeypatch):
    monitor, _asset = _open(workbench, monkeypatch)
    _Recorder.made = []
    monkeypatch.setattr(studio_source_monitor, "QDrag", _Recorder)
    surface = monitor.surface
    playing = []
    monkeypatch.setattr(monitor, "toggle_play", lambda: playing.append(True))
    small = max(0, QApplication.startDragDistance() - 2)
    _mouse(surface, QEvent.Type.MouseButtonPress, 40, 40, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    _mouse(surface, QEvent.Type.MouseMove, 40 + small, 40, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    _mouse(surface, QEvent.Type.MouseButtonRelease, 40 + small, 40, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
    # Moving afterwards without a button held is not a drag either.
    _mouse(surface, QEvent.Type.MouseMove, 140, 90, Qt.MouseButton.NoButton, Qt.MouseButton.NoButton)
    assert _Recorder.made == [] and playing == [] and surface.origin is None
    assert workbench.undo_stack.count() == 0


@pytest.mark.parametrize(("width", "height"), [(1920, 1080), (1080, 1920), (720, 1280), (2560, 1080)])
def test_frames_are_whole_inside_the_picture_row(app, workbench, monkeypatch, width, height):
    monitor, _asset = _open(workbench, monkeypatch, width=width, height=height)
    for size in ((1500, 980), (700, 980), (1500, 640)):
        workbench.resize(*size); QApplication.processEvents()
        monitor._fit_picture()
        row = monitor.picture_row
        frame = QRect(monitor.visual.mapTo(row, QPoint()), monitor.visual.size())
        assert row.rect().contains(frame), (size, frame, row.rect())
        assert abs(frame.width() / frame.height() - width / height) < .02 * width / height + 1 / frame.height()
        # As large as the row allows: it touches both sides or both ends.
        assert frame.width() >= row.width() - 1 or frame.height() >= row.height() - 1


def test_the_desk_follows_the_picture_and_the_spare_room_stays_below(app, workbench, monkeypatch):
    """2026-12-10 (user): the preview took a little too much of the panel. By default the picture is
    at most ``SHARE`` of the monitor's height with no plate above or below it, and the desk follows
    it right under the size grip (it used to take every pixel the desk left, 2026-12-04)."""
    from twobyteasr.studio import source_view_size
    monitor, _asset = _open(workbench, monkeypatch)
    monitor.view_sizes.clear()
    workbench.resize(1500, 980); QApplication.processEvents()
    monitor._fit_picture(); QApplication.processEvents()
    assert monitor.content.height() <= 180, monitor.content.height()      # the old desk took 263 px
    assert monitor.picture_row.height() == monitor.visual.height()
    assert monitor.visual.height() <= round(source_view_size.SHARE * monitor.height()) + 1
    grip = monitor.size_grip.geometry()
    assert grip.top() == monitor.picture_row.geometry().bottom() + 1
    assert 0 <= monitor.content.geometry().top() - grip.bottom() <= 8


def test_mascot_keeps_out_of_the_source_monitor_and_is_never_masked(app, workbench, monkeypatch):
    from twobyteasr.app.bunny_errands import BunnyErrands
    monitor, _asset = _open(workbench, monkeypatch)

    class Guard:
        def _studio(self):
            return workbench
        _source_controls = BunnyErrands._source_controls
    controls = Guard()._source_controls()
    assert monitor.picture_row in controls and monitor.content in controls
    assert not hasattr(BunnyErrands, "_mask_source_controls") and not hasattr(BunnyErrands, "_watch_source_guard")
