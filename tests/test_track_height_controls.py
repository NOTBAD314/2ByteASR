"""Track height from lane edges and the 轨道高度 button (2026-12-10 user feedback).

A lane's lower edge drags in the track header and at the small handle at the right end of the
lanes (2026-12-17: no longer in between, where the hint came up while merely passing); the edge
and the height show after a short rest; a double click restores the default; the button above the
track names sets 默认 / 小 / 中 / 大 per kind.
"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidgetAction


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def timeline(app):
    from twobyteasr.studio.studio_timeline import WaveformTimeline

    widget = WaveformTimeline()
    widget.resize(1600, 520)
    widget.show()
    app.processEvents()
    yield widget
    widget.close()


def _speakers_timeline(app, count=3, size=(1600, 900)):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
    from twobyteasr.studio.studio_timeline import WaveformTimeline

    ids = [f"S0{index}" for index in range(count)]
    cues = [StudioCue(f"c{index}", index * 2000, index * 2000 + 1500, f"第{index}句",
                      speaker_id=ids[index % count]) for index in range(count * 2)]
    project = SubtitleProject(StudioMedia("unavailable.mp4", duration_ms=count * 4000 + 2000),
                              speakers=[StudioSpeaker(key, key) for key in ids], cues=cues)
    widget = WaveformTimeline()
    widget.resize(*size)
    widget.thumbnail_requests_enabled = False
    widget.set_project(project)
    widget.show()
    app.processEvents()
    return widget


def _mouse(event_type, x, y, buttons=Qt.MouseButton.NoButton, button=Qt.MouseButton.NoButton):
    return QMouseEvent(event_type, QPointF(x, y), QPointF(x, y), button, buttons, Qt.KeyboardModifier.NoModifier)


LEFT = Qt.MouseButton.LeftButton


def _drag(timeline, x, y, dy):
    timeline.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, x, y, LEFT, LEFT))
    timeline.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, x, y + dy, LEFT, LEFT))


def _grip(timeline, kind="video", key="V1"):
    rects = timeline._video_track_rects() if kind == "video" else timeline._audio_track_rects()
    return timeline._track_resize_grip((rects.get(key) or next(iter(rects.values()))).bottom()).center()


def test_passing_over_an_edge_on_the_lanes_shows_nothing(timeline):
    bottom = round(timeline._video_track_rects()["V1"].bottom())
    for x in (300, 800, 1200):
        for dy in (-5, 0, 5):
            timeline.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, x, bottom + dy))
            assert timeline._track_resize_hover_target == "" and timeline.cursor().shape() != Qt.CursorShape.SizeVerCursor
            assert timeline._track_resize_target_at(QPoint(x, bottom + dy)) is None


def test_the_handle_at_the_right_end_drags_and_speaks_only_after_a_rest(app, timeline):
    at = _grip(timeline)
    timeline.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, at.x(), at.y()))
    assert timeline.cursor().shape() == Qt.CursorShape.SizeVerCursor
    assert timeline._track_resize_hover_target == "video:V1" and timeline._track_resize_near
    assert not timeline._track_resize_hint and timeline.toolTip() == ""
    QTest.qWait(timeline.RESIZE_HINT_MS + 80)
    assert timeline._track_resize_hint
    timeline.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, at.x(), at.y() - 20))
    assert timeline._track_resize_hover_target == "" and not timeline._track_resize_hint
    assert timeline.cursor().shape() != Qt.CursorShape.SizeVerCursor
    timeline.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, 700, at.y() - 20))
    assert not timeline._track_resize_near
    before = timeline._video_track_height()
    _drag(timeline, at.x(), at.y(), 30)
    assert timeline._video_track_height() == before + 30
    timeline.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, at.x(), at.y() + 30, Qt.MouseButton.NoButton, LEFT))
    timeline._reset_track_height_kind("")


def test_the_handles_are_drawn_faint_and_light_up_when_near(app):
    timeline = _speakers_timeline(app)
    try:
        edge = next(target for target in timeline._track_resize_targets() if not target[4])[2]     # no pictures here
        box = timeline._track_resize_grip(edge).center()

        def strength():
            app.processEvents()
            image = timeline.grab().toImage()
            ratio = image.devicePixelRatio() or 1.0
            away = image.pixelColor(round((box.x() - 60) * ratio), round(box.y() * ratio))
            return max(sum(abs(a - b) for a, b in zip(image.pixelColor(round((box.x() + dx) * ratio), round((box.y() + dy) * ratio)).getRgb()[:3],
                                                      away.getRgb()[:3])) for dx in range(-4, 5) for dy in (-5, -4, -3, 3, 4, 5))
        timeline._approach_resize_grips(None)
        idle = strength()
        timeline._approach_resize_grips(box)
        assert 0 < idle < strength()
    finally:
        timeline.close()


def test_header_edge_is_a_handle_but_header_buttons_win(timeline):
    from twobyteasr.studio.studio_track_header import CONTROL_LEFT

    timeline.set_track_height("audio", 24)   # the smallest lane: its buttons fill the row
    audio = timeline._audio_track_rects()["A1"]
    inside = round(audio.bottom()) - 3
    assert timeline._track_resize_target_at(QPoint(60, inside))[1] == "audio:A1"
    assert timeline._track_resize_target_at(QPoint(CONTROL_LEFT + 6, inside)) is None
    timeline.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, 60, round(audio.bottom())))
    assert timeline.cursor().shape() == Qt.CursorShape.SizeVerCursor


def test_header_drag_follows_the_pointer_and_release_keeps_it(timeline):
    timeline._reset_track_height_kind("")
    bottom = round(timeline._video_track_rects()["V1"].bottom())
    _drag(timeline, 60, bottom, 44)
    assert timeline._video_track_height() == 58 + 44
    assert timeline._video_track_rects()["V1"].bottom() == pytest.approx(bottom + 44)
    timeline.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, 60, bottom + 44, Qt.MouseButton.NoButton, LEFT))
    assert timeline._track_resize_drag is None
    assert timeline.track_heights() == {"video": 102}
    timeline.mouseDoubleClickEvent(_mouse(QEvent.Type.MouseButtonDblClick, 60, bottom + 44, LEFT, LEFT))
    assert timeline.track_heights() == {}


def test_subtitle_row_edges_in_the_header_follow_the_pointer(app):
    timeline = _speakers_timeline(app)
    try:
        timeline.set_track_height("subtitle", 60)
        rows = [rect for kind, _key, rect in timeline._row_layout()[3] if kind == "speaker"]
        second = round(rows[1].bottom())
        target = timeline._track_resize_target_at(QPoint(60, second))
        assert target[:2] == ("subtitle", "subtitle:S01") and target[3] == 2 and target[4]
        # On the lanes that gap belongs to the captions.
        assert timeline._track_resize_target_at(QPoint(900, second)) is None
        _drag(timeline, 60, second, 20)
        assert timeline._speaker_track_height() == 70   # two rows above the edge share the 20 px
        rows = [rect for kind, _key, rect in timeline._row_layout()[3] if kind == "speaker"]
        assert rows[1].bottom() == pytest.approx(second + 20)
        timeline.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, 60, second + 20, Qt.MouseButton.NoButton, LEFT))
        assert timeline.track_heights() == {"subtitle": 70}
    finally:
        timeline.close()


def test_translation_row_keeps_its_presses_in_bilingual_view(app):
    # A press in the translation row selects a translation (mousePressEvent asks that row first),
    # so the subtitle edge at its foot is offered only from below, where a press really drags.
    timeline = _speakers_timeline(app, count=2)
    try:
        timeline.set_bilingual(True)
        translation = timeline._track_layout()[1]
        foot = round(translation.bottom())
        assert timeline._track_resize_target_at(QPoint(900, foot - 3)) is None
        assert timeline._track_resize_target_at(QPoint(60, foot - 3)) is None
        assert timeline._track_resize_target_at(QPoint(900, foot + 3)) is None      # the lanes are no handle
        target = timeline._track_resize_target_at(QPoint(round(timeline._content_right()) - 12, foot + 3))
        assert target is not None and target[0] == "subtitle"
    finally:
        timeline.close()


def test_hovered_edge_is_drawn_in_the_accent(app, timeline):
    bottom = round(timeline._video_track_rects()["V1"].bottom())
    timeline.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, 60, bottom))
    QTest.qWait(timeline.RESIZE_HINT_MS + 80)
    image = timeline.grab().toImage()
    ratio = image.devicePixelRatio() or 1.0
    accent = QColor(timeline._timeline_palette().playhead)
    x = timeline._content_right() - 60
    edge = image.pixelColor(round(x * ratio), round((bottom - 0.5) * ratio))
    assert abs(edge.red() - accent.red()) + abs(edge.green() - accent.green()) + abs(edge.blue() - accent.blue()) < 40
    timeline.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, 300, bottom - 20))
    app.processEvents()
    image = timeline.grab().toImage()
    assert image.pixelColor(round(x * ratio), round((bottom - 0.5) * ratio)) != edge


def test_edge_label_says_height_and_that_all_tracks_change():
    from twobyteasr.studio.timeline_track_height import edge_label

    assert edge_label("video", 58) == "视频轨高度 58 px · 上下拖动调整，双击恢复默认"
    assert edge_label("audio", 90, dragging=True) == "音频轨高度 90 px · 所有音频轨一起调整"


def test_panel_sets_presets_marks_choice_and_resets(timeline):
    from twobyteasr.studio.timeline_track_height import PRESETS, TrackHeightPanel

    panel = TrackHeightPanel(timeline)
    try:
        def checked(kind):
            return [size for size, button in panel.size_buttons[kind].items() if button.isChecked()]

        assert [checked(kind) for kind in ("video", "audio", "subtitle")] == [["default"]] * 3
        assert not panel.reset_button.isEnabled()
        panel.size_buttons["video"]["large"].click()
        panel.size_buttons["audio"]["small"].click()
        assert timeline.track_heights() == {"video": PRESETS["video"]["large"], "audio": PRESETS["audio"]["small"]}
        assert {rect.height() for rect in timeline._video_track_rects().values()} == {PRESETS["video"]["large"]}
        assert checked("video") == ["large"] and checked("audio") == ["small"] and checked("subtitle") == ["default"]
        assert panel.value_labels["video"].text() == f"{PRESETS['video']['large']} px"
        assert panel.reset_button.isEnabled()
        # A dragged height matches no preset: nothing is marked, the value shows.
        timeline.set_track_height("video", 97)
        panel.sync()
        assert checked("video") == [] and panel.value_labels["video"].text() == "97 px"
        panel.size_buttons["audio"]["default"].click()
        assert "audio" not in timeline.track_heights()
        panel.reset_button.click()
        assert timeline.track_heights() == {} and not panel.reset_button.isEnabled()
        for kind, sizes in PRESETS.items():
            low, high = timeline.TRACK_HEIGHT_BOUNDS[kind]
            assert all(low <= value <= high for value in sizes.values())
    finally:
        panel.deleteLater()


def test_button_beside_plus_opens_the_panel(app, timeline):
    from twobyteasr.studio.timeline_track_height import install_track_height_button

    plus = SimpleNamespace(x=lambda: 10, width=lambda: 26)
    page = SimpleNamespace(timeline=timeline, timeline_add_track_button=plus)
    button = install_track_height_button(page)
    app.processEvents()
    assert button.isVisible() and button.text() == "轨道高度" and button.x() == 42
    assert button.geometry().bottom() < timeline.RULER_HEIGHT
    assert button.geometry().right() < timeline.TRACK_HEADER_WIDTH
    menu = button.menu()
    holders = [action for action in menu.actions() if isinstance(action, QWidgetAction)]
    assert holders and holders[0].defaultWidget() is page.track_height_panel
    timeline.set_track_height("video", 120)
    button.click()
    app.processEvents()
    assert menu.isVisible()
    assert page.track_height_panel.value_labels["video"].text() == "120 px"   # synced on opening
    menu.close()
