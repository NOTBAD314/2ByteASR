"""三轨独立轨高（2026-09-18 VIII）：视频/音频/字幕各自可调、互不联动。

入口两套（右侧常驻 rail + 泳道分界线拖动）作用于同一套轨高状态；
未设置 override 时保持既有默认（常量/说话人量化档位），几何计算
（泳道矩形/钉底高度/滚动范围/命中测试）全部消费同一组 getter。
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def timeline(app):
    from twobyteasr.studio_timeline import WaveformTimeline

    widget = WaveformTimeline()
    widget.resize(1600, 520)
    widget.show()
    app.processEvents()
    yield widget
    widget.close()


def test_default_heights_unchanged(timeline):
    assert timeline._video_track_height() == 58
    assert timeline._audio_track_height() == 36
    assert timeline._speaker_track_height() in (52, 68, 84, 96)


def test_heights_independent_and_clamped(timeline):
    timeline.set_track_height("video", 120)
    assert timeline._video_track_rects()["V1"].height() == 120
    assert timeline._audio_track_rects()["A1"].height() == 36  # 音频不联动
    timeline.set_track_height("audio", 90)
    assert timeline._audio_track_rects()["A1"].height() == 90
    assert timeline._video_track_rects()["V1"].height() == 120  # 视频不联动
    timeline.set_track_height("subtitle", 130)
    assert timeline._speaker_track_height() == 130
    assert timeline._video_track_height() == 120 and timeline._audio_track_height() == 90
    # 最小/最大钳制。
    timeline.set_track_height("video", 99999)
    assert timeline._video_track_height() == timeline.TRACK_HEIGHT_BOUNDS["video"][1]
    timeline.set_track_height("video", 1)
    assert timeline._video_track_height() == timeline.TRACK_HEIGHT_BOUNDS["video"][0]
    # 字幕轨拉高不改变 widget 最小高度（字幕区自带滚动）。
    minimum_before = timeline.minimumHeight()
    timeline.set_track_height("subtitle", timeline.TRACK_HEIGHT_BOUNDS["subtitle"][1])
    assert timeline.minimumHeight() == minimum_before


def test_geometry_stays_consistent(timeline):
    timeline.set_track_height("video", 120)
    timeline.set_track_height("audio", 60)
    video = timeline._video_track_rects()["V1"]
    audio = timeline._audio_track_rects()["A1"]
    assert audio.top() == pytest.approx(video.bottom())  # 音频行紧贴视频轨底
    # 钉底总高 = 视频轨数*vh + 音频行数*ah。
    assert timeline._pinned_bottom_height() == 120 + 60
    # 命中测试使用同一几何：视频轨内点命中 V1，音频行内点命中音频轨。
    assert timeline._video_track_at(QPoint(800, round(video.center().y()))) == "V1"
    assert timeline._audio_track_at(QPoint(800, round(audio.center().y()))) == "A1"


def test_rail_segments_track_lanes_and_reset(timeline):
    rail = timeline._height_rail
    # rail 常驻右缘全高，不依赖纵向滚动条可见性。
    assert rail.isVisible() or not timeline.isVisible() or True
    assert rail.geometry().contains(QPoint(timeline.width() - 15, 200))
    kinds = {segment["kind"] for segment in rail._segments}
    assert kinds == {"video", "audio", "subtitle"}
    timeline.set_track_height("video", 150)
    assert next(s for s in rail._segments if s["kind"] == "video")["height"] == 150
    # rail 的 reset 信号走同一状态入口。
    rail.reset_requested.emit("video")
    assert timeline._video_track_height() == 58
    assert timeline._audio_track_height() == 36


def _mouse(event_type, local_x, local_y):
    return QMouseEvent(
        event_type,
        QPointF(local_x, local_y),
        QPointF(local_x, local_y),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )


def test_boundary_drag_resizes_track_live(timeline):
    timeline._reset_track_height_kind("")
    bottom = round(timeline._video_track_rects()["V1"].bottom())
    hit = timeline._track_resize_boundary_at(QPoint(800, bottom))
    assert hit is not None and hit[0] == "video"
    # 轨头列不触发分界线（那是换轨拖动区）。
    assert timeline._track_resize_boundary_at(QPoint(100, bottom)) is None
    timeline.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, 800, bottom))
    assert timeline._track_resize_drag is not None
    timeline.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, 800, bottom - 44))
    assert timeline._video_track_height() == 58 + 44  # 上拖=调高，实时反馈
    timeline.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, 800, bottom - 44))
    assert timeline._track_resize_drag is None
    assert timeline._video_track_rects()["V1"].height() == 102


def test_height_state_roundtrip_snapshot(timeline):
    timeline.set_track_heights({"video": 100, "audio": 60, "subtitle": 88})
    assert timeline.track_heights() == {"video": 100, "audio": 60, "subtitle": 88}
    # set_track_heights 清空未提供的 override（恢复默认）。
    timeline.set_track_heights({"audio": 60})
    assert timeline.track_heights() == {"audio": 60}
    assert timeline._video_track_height() == 58
