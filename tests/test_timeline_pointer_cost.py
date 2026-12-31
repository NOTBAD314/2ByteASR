"""Pointer work depends on the hit area, not the length of the visible project."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.studio.studio_timeline import WaveformTimeline


@pytest.fixture
def timeline():
    app = QApplication.instance() or QApplication([])
    t = WaveformTimeline()
    t.resize(1200, 500)
    yield t
    t._thumbnails.close()
    t._thumbnails.thread.join(2)
    t.close()
    t.deleteLater()
    app.processEvents()


def scene(t, cues, duration):
    project = SubtitleProject(StudioMedia("missing.mp4", duration_ms=duration),
                              speakers=[StudioSpeaker("S", "Speaker")], cues=cues)
    project.validate()
    t.set_project(project)
    t.set_visible_window(0, duration)
    return round(t._track_layout()[0]["S"].center().y())


def test_hover_queries_local_intervals_once_and_drops_layout_after_each_sample(timeline, monkeypatch):
    t = timeline
    cues = [StudioCue(str(i), i * 3000, i * 3000 + 2500, "line", "S") for i in range(1350)]
    y = scene(t, cues, 4_140_000)
    queries, eyes = [], []
    query, visible = t._cues_intersecting, t._subtitle_cue_visible

    def intervals(start, end):
        queries.append((start, end))
        return query(start, end)

    def eye(cue):
        eyes.append(cue.speaker_id)
        return visible(cue)

    monkeypatch.setattr(t, "_cues_intersecting", intervals)
    monkeypatch.setattr(t, "_subtitle_cue_visible", eye)
    pos = QPointF(620, y)
    for hidden in (False, True):
        if hidden:
            t.hidden_speakers.add("S")
        event = QMouseEvent(QEvent.MouseMove, pos, pos, Qt.NoButton, Qt.NoButton, Qt.NoModifier)
        t.mouseMoveEvent(event)
        assert (t._resize_hover is None) == hidden
        assert t._pointer_geometry_cache is None
    assert eyes == ["S", "S"]
    assert len(queries) == 2
    assert all(0 < end - start < 120_000 for start, end in queries)


def test_press_reuses_lane_rects_only_until_publication(timeline, monkeypatch):
    t = timeline
    y = scene(t, [StudioCue("one", 0, 4000, "a", "S")], 10_000)
    reads = []
    rects = t._video_track_rects

    def observed():
        result = rects()
        if t._pointer_geometry_cache is not None:
            reads.append(result)
        return result

    monkeypatch.setattr(t, "_video_track_rects", observed)
    pos = QPoint(round(t._time_to_x(7000)), y)
    QTest.mousePress(t, Qt.LeftButton, pos=pos)
    assert len(reads) > 1
    assert all(value is reads[0] for value in reads)
    assert t._pointer_geometry_cache is None
    assert rects() is not reads[0]
    QTest.mouseRelease(t, Qt.LeftButton, pos=pos)


def test_long_overlap_tied_edges_and_live_preview(timeline):
    t = timeline
    y = scene(t, [StudioCue("long", 0, 9000, "a", "S"),
                  StudioCue("first", 1000, 3000, "b", "S"),
                  StudioCue("next", 3000, 5000, "c", "S")], 10_000)
    # Ten milliseconds per logical pixel makes the inclusive edge test exact.
    t.set_visible_window(0, (t._content_right() - t.TRACK_HEADER_WIDTH) * 10)

    def hit(ms):
        cue, mode = t._cue_at(QPoint(round(t._time_to_x(ms)), y))
        return cue.id, mode

    assert hit(900) == ("first", "left")
    assert hit(5100) == ("next", "right")
    assert hit(5100 + 10) == ("long", "move")
    assert hit(3000) == ("first", "right")
    t.selected_id = "next"
    assert hit(3000) == ("next", "left")
    assert hit(4000) == ("next", "move")
    t._timing_preview = {"next": SimpleNamespace(start_ms=6000, end_ms=8000, speaker_id="S")}
    assert hit(4000) == ("long", "move")
    assert hit(6000) == ("next", "left")


def test_ruler_scrub_does_not_hit_lanes_or_rebuild_static_picture(timeline, monkeypatch):
    t = timeline
    scene(t, [StudioCue("one", 0, 4000, "a", "S")], 10_000)
    t.show()
    QApplication.processEvents()
    assert t._static_timeline_cache
    calls = []
    for method in ("_cue_at", "_audio_track_at", "_caption_seam_at", "_render_static"):
        original = getattr(t, method)

        def observed(*args, func=original, key=method, **kwargs):
            calls.append(key)
            return func(*args, **kwargs)

        monkeypatch.setattr(t, method, observed)
    QTest.mousePress(t, Qt.LeftButton, pos=QPoint(430, 14))
    assert t._scrub_drag
    pos = QPointF(710, 14)
    t.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, pos, pos, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    QTest.mouseRelease(t, Qt.LeftButton, pos=pos.toPoint())
    QApplication.processEvents()
    assert not t._scrub_drag
    assert t.playhead_ms == t._x_to_time(pos.x())
    assert t._playhead_paint["project_ms"] == t.playhead_ms
    assert not calls


def test_pan_validated_media_with_shift_ruler_and_middle_button(timeline):
    t = timeline
    scene(t, [], 120_000)
    assert t._duration_ms() == 120_000
    t.set_visible_window(30_000, 20_000)
    t.show()
    QApplication.processEvents()
    assert t.visible_start_ms == 30_000
    seeks = []
    t.seek_requested.connect(seeks.append)
    QTest.mousePress(t, Qt.LeftButton, Qt.ShiftModifier, QPoint(700, 12))
    QTest.mouseMove(t, QPoint(600, 12))
    QTest.mouseRelease(t, Qt.LeftButton, Qt.ShiftModifier, QPoint(600, 12))
    shifted = t.visible_start_ms
    assert shifted > 30_000
    QTest.mousePress(t, Qt.MiddleButton, pos=QPoint(700, 100))
    QTest.mouseMove(t, QPoint(780, 100))
    QTest.mouseRelease(t, Qt.MiddleButton, pos=QPoint(780, 100))
    assert t.visible_start_ms < shifted
    assert not seeks
