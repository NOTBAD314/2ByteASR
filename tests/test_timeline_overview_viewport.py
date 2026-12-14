"""Viewport-aligned review markers and bounded local navigation."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.studio.timeline_overview import TimelineOverview


@pytest.fixture(scope='module', autouse=True)
def application():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def view(application):
    project = SubtitleProject(media=StudioMedia('', duration_ms=1_000_000), cues=[
        StudioCue('early', 2000, 3000, '片头错误'),
        StudioCue('edge', 95_000, 105_000, '跨越左边缘'),
        StudioCue('local', 110_000, 120_000, '当前窗口错误'),
        StudioCue('right', 155_000, 170_000, '跨越右边缘'),
        StudioCue('late', 950_000, 951_000, '片尾错误')])
    timeline = WaveformTimeline()
    timeline.resize(1000, 350)
    timeline.set_project(project)
    timeline.set_visible_window(100_000, 60_000)
    overview = TimelineOverview(SimpleNamespace(project=project), timeline)
    overview.resize(1000, overview.HEIGHT)
    overview.show()
    application.processEvents()
    yield overview, timeline
    overview.close()
    timeline.close()
    overview.deleteLater()
    timeline.deleteLater()
    application.processEvents()


def test_markers_include_only_cues_intersecting_the_visible_interval(view):
    overview, _ = view
    assert {cue.id for cue in overview._cues()[1]} == {'edge', 'local', 'right'}


def test_indexed_overview_matches_original_marker_pixels(view, monkeypatch):
    from PySide6.QtGui import QColor, QPainter, QPixmap
    from twobyteasr.design.studio_theme import studio_status_colors
    from twobyteasr.design.timeline_theme import timeline_palette
    from twobyteasr.projects.studio_revisions import RenderCueDTO
    from twobyteasr.studio.studio_cue_table import _cue_review_level
    from twobyteasr.timeline.caption_interval_tree import CaptionTree
    overview, timeline = view
    project = overview.page.project
    project.render_settings['_cue_domain'] = 'timeline'
    project._review_risks_cache = risks = {'local': {'level': 'high'}, 'right': {'level': 'medium'}}
    rows = timeline.visible_cues()
    marker = QPixmap(int(overview._track().width()), int(overview._track().height()))
    marker.fill(Qt.GlobalColor.transparent)
    colors = studio_status_colors()
    plain = QColor(timeline_palette().header_name)
    plain.setAlpha(70)
    with QPainter(marker) as painter:
        for cue in rows:
            left = max(0, int(overview._x(cue.start_ms) - overview._track().left()))
            right = min(marker.width(), max(left + 1, int(overview._x(cue.end_ms) - overview._track().left())))
            level = _cue_review_level(project, cue, risks)
            if level == 'confident':
                painter.fillRect(left, 4, right - left, 4, plain)
            else:
                color = QColor(colors['issue' if level == 'high' else 'pending'][1])
                painter.fillRect(left, 0, max(2, right - left), marker.height(), color)
    timeline._caption_tree = CaptionTree.capture(RenderCueDTO.capture(cue) for cue in project.cues)
    monkeypatch.setattr(timeline, 'visible_cues', lambda: pytest.fail('expanded the whole caption tree'))
    overview._build_markers(project, overview._cues()[1], overview._key(project))
    assert marker.toImage() == overview._markers.toImage()
    monkeypatch.setattr(timeline, 'visible_cues', lambda: rows)
    monkeypatch.setattr(timeline, '_timing_preview', {'local': object()})
    assert overview._cues()[1] is rows


def test_hidden_strip_stops_polling_and_restarts_on_show(view):
    overview, _ = view
    assert overview._timer.isActive()
    overview.hide()
    assert not overview._timer.isActive()
    overview.show()
    assert overview._timer.isActive()


def test_dense_follow_matches_every_pixel_of_full_marker_redraw(view, monkeypatch):
    from twobyteasr.projects.studio_revisions import RenderCueDTO
    from twobyteasr.timeline.caption_interval_tree import CaptionTree
    overview, timeline = view
    project = overview.page.project
    project.render_settings['_cue_domain'] = 'timeline'
    rows = [StudioCue(f'row-{i}', i * 510, i * 510 + (2300 if i % 13 == 0 else 340), '台词')
            for i in range(1600)]
    timeline._caption_tree = tree = CaptionTree.capture(RenderCueDTO.capture(cue) for cue in rows)
    timeline.visible_duration_ms = 760_000
    project._review_risks_cache = {cue.id: {'level': 'high' if i % 3 else 'suggested'}
                                   for i, cue in enumerate(rows) if i % 7 in (0, 1)}
    expected = TimelineOverview(overview.page, timeline)
    expected.resize(overview.size())
    for start in (0, 17, 18, 125, 514, 48_000, 48_017, 17_000, 180_123):
        timeline.visible_start_ms = start
        overview._build_markers(project, overview._cues()[1], overview._key(project))
        assert overview._dense_rows is not None
        with monkeypatch.context() as patch:
            patch.setattr(timeline, '_caption_tree', None)
            expected._build_markers(project, tree.query_range(start, start + timeline.visible_duration_ms),
                                    expected._key(project))
        assert overview._markers.toImage() == expected._markers.toImage(), start
    expected.deleteLater()


def test_marker_coordinates_match_the_timeline_ruler(view):
    overview, timeline = view
    assert overview._x(110_000) == timeline._time_to_x(110_000)
    assert overview._ms(overview._track().center().x()) == 130_000


def test_scroll_and_zoom_both_invalidate_the_marker_cache(view):
    overview, timeline = view
    overview.grab()
    original = overview._marker_key
    timeline.set_visible_window(300_000, 60_000)
    overview.grab()
    scrolled = overview._marker_key
    assert scrolled != original
    assert not overview._cues()[1]
    timeline.set_visible_window(300_000, 15_000)
    overview.grab()
    assert overview._marker_key != scrolled


def test_click_uses_local_time_instead_of_project_fraction(view):
    overview, timeline = view
    track = overview._track()
    point = QPoint(round(track.left() + track.width() * .75), round(track.center().y()))
    QTest.mouseClick(overview, Qt.MouseButton.LeftButton, pos=point)
    assert 114_000 <= timeline.visible_start_ms <= 116_000
    assert timeline.visible_duration_ms == 60_000


def test_drag_keeps_the_press_window_as_its_coordinate_frame(view):
    overview, timeline = view
    track = overview._track()
    point = QPoint(round(track.left() + track.width() * .75), round(track.center().y()))
    QTest.mousePress(overview, Qt.MouseButton.LeftButton, pos=point)
    after_press = timeline.visible_start_ms
    for _ in range(5):
        overview._jump(point.x())
        assert timeline.visible_start_ms == after_press
    overview._jump(track.right() + 10_000)
    assert timeline.visible_start_ms == 130_000
    QTest.mouseRelease(overview, Qt.MouseButton.LeftButton, pos=point)
    assert overview._drag_window is None


def test_header_click_does_not_navigate(view):
    overview, timeline = view
    QTest.mouseClick(overview, Qt.MouseButton.LeftButton, pos=QPoint(5, 9))
    assert timeline.visible_start_ms == 100_000


def test_empty_tail_uses_the_same_visible_coordinates_as_the_ruler(view):
    overview, timeline = view
    timeline.set_visible_window(990_000, 60_000)
    assert overview._ms(overview._track().right() + 1000) == timeline.visible_start_ms + timeline.visible_duration_ms


def test_playback_follow_repaints_without_waiting_for_the_poll_timer(view, application):
    overview, timeline = view
    overview._timer.stop()
    before = overview._marker_key
    assert timeline._follow_scroll(101_234)
    application.processEvents()
    assert overview._marker_key != before
    assert overview._painted_state[1] == 101_234


def test_scrollbar_repaints_without_polling(view, application):
    overview, timeline = view
    overview._timer.stop()
    timeline.horizontal_scrollbar.setValue(104_321)
    application.processEvents()
    assert overview._painted_state[1] == 104_321


def test_playhead_alone_keeps_markers_fixed(view, application):
    overview, timeline = view
    before = overview._marker_key
    timeline.set_playhead(112_345)
    application.processEvents()
    overview._tick()
    application.processEvents()
    assert overview._marker_key == before


def test_cursor_only_paint_reuses_markers_without_querying_cues(view, application, monkeypatch):
    overview, timeline = view
    overview.grab()
    def fail():
        raise AssertionError('cursor-only paint enumerated captions')
    monkeypatch.setattr(overview, '_cues', fail)
    timeline.set_playhead(112_000)
    overview._tick()
    application.processEvents()
    overview.grab()
