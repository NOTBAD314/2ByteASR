"""Pointer drafts have a single exit and never own a page after interruption."""
import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_timeline import WaveformTimeline


@pytest.fixture
def timeline():
    app = QApplication.instance() or QApplication([])
    view = WaveformTimeline()
    view.resize(1120, 480)
    view.set_project(SubtitleProject(StudioMedia('', duration_ms=12000), cues=[
        StudioCue('a', 1000, 3000, '第一句', speaker_id='speaker'),
        StudioCue('b', 4200, 6000, '第二句', speaker_id='speaker'),
    ]))
    view.set_visible_window(0, 10000)
    view.snap_enabled = view.thumbnail_requests_enabled = False
    view.show()
    app.processEvents()
    try:
        yield view
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def point(view, milliseconds, offset=0):
    y = view._track_layout()[0]['speaker'].center().y()
    return QPoint(round(view._time_to_x(milliseconds)), round(y + offset))


def interrupt(view, reason):
    if reason == 'escape':
        QTest.keyClick(view, Qt.Key_Escape)
    elif reason == 'hide':
        view.hide()
    elif reason == 'project':
        view.set_project(None)
    elif reason == QEvent.FocusOut:
        QApplication.sendEvent(view, QFocusEvent(reason))
    elif reason == 'no_buttons':
        from PySide6.QtGui import QMouseEvent
        at = point(view, 3800).toPointF()
        QApplication.sendEvent(view, QMouseEvent(QEvent.MouseMove, at, view.mapToGlobal(at),
                                                Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    else:
        QApplication.sendEvent(view, QEvent(reason))


@pytest.mark.parametrize('reason', [QEvent.FocusOut, QEvent.UngrabMouse, QEvent.WindowDeactivate,
                                    'hide', 'project', 'escape', 'no_buttons'])
def test_cancel_retires_draft_queued_move_and_late_mouse_up(timeline, reason):
    view = timeline
    commits, finishes, interactions, navigation = [], [], [], []
    view.timing_edit_committed.connect(commits.append)
    view.timing_edit_finished.connect(finishes.append)
    view.interaction_changed.connect(interactions.append)
    view.cue_navigation_requested.connect(navigation.append)
    start, end = point(view, 2000), point(view, 2500)
    QTest.mousePress(view, Qt.LeftButton, pos=start)
    QTest.mouseMove(view, end)
    assert view._drag
    interrupt(view, reason)
    QTest.mouseRelease(view, Qt.LeftButton, pos=end)
    QApplication.processEvents()
    assert finishes == [False] and interactions == [True, False]
    assert not commits and not navigation and not view._pointer_owns_view()
    assert not view._timing_preview and not view._timing_frame_timer.isActive()


def test_cancel_before_distance_threshold_cannot_navigate(timeline):
    navigation = []
    timeline.cue_navigation_requested.connect(navigation.append)
    start = point(timeline, 2000)
    QTest.mousePress(timeline, Qt.LeftButton, pos=start)
    QTest.keyClick(timeline, Qt.Key_Escape)
    QTest.mouseRelease(timeline, Qt.LeftButton, pos=start)
    assert not navigation


@pytest.mark.parametrize('reason', [None, 'escape', QEvent.UngrabMouse, 'project'])
def test_marquee_moves_do_not_publish_table_selection_or_rebuild_base(timeline, monkeypatch, reason):
    view = timeline
    updates, builds = [], []
    view.selection_changed.connect(updates.append)
    start, end = point(view, 600, -10), point(view, 5300, 10)
    QTest.mousePress(view, Qt.LeftButton, pos=start)
    QApplication.processEvents()
    assert view._marquee_origin is not None
    updates.clear()
    render = view._render_static
    def record(*args, **kwargs):
        builds.append(True)
        return render(*args, **kwargs)
    monkeypatch.setattr(view, '_render_static', record)
    for at, expected in [(2200, {'a'}), (5300, {'a', 'b'})]:
        QTest.mouseMove(view, point(view, at, 10))
        QApplication.processEvents()
        assert view.clip_selection().cue_ids == expected
    during = list(updates), len(builds)
    if reason is not None:
        interrupt(view, reason)
    QTest.mouseRelease(view, Qt.LeftButton, pos=end)
    assert during == ([], 0)
    assert view._marquee_rect is None and not view._marquee_candidates
    if reason is None:
        assert updates == [{'a', 'b'}]
    else:
        assert not view.clip_selection().cue_ids and not any(updates)


def test_resize_moves_paint_only_caption_content_and_commit_once(timeline, monkeypatch):
    view = timeline
    commits, headers = [], []
    view.timing_edit_committed.connect(commits.append)
    start = point(view, 2990)
    QTest.mousePress(view, Qt.LeftButton, pos=start)
    assert view._drag[1] == 'right'
    QApplication.processEvents()
    paint = view._paint_header_cards
    def record(*args):
        headers.append(True)
        return paint(*args)
    monkeypatch.setattr(view, '_paint_header_cards', record)
    for at in (3300, 3600, 3800):
        QTest.mouseMove(view, point(view, at))
        view._flush_timing_preview()
        QApplication.processEvents()
    draft = view._timing_preview['a']
    assert view.project.cues[0].end_ms == 3000 and not commits
    while_dragging = len(headers)
    QTest.mouseRelease(view, Qt.LeftButton, pos=point(view, 3800))
    assert commits == [{'a': draft}] and draft.end_ms > 3700
    assert while_dragging == 0


@pytest.mark.parametrize('dpr', [1., 1.25, 1.75])
def test_wheel_burst_shifts_in_both_directions_then_settles_exactly(dpr):
    from tests.test_timeline_static_damage import _timeline, _project, _full, _picture
    from tests.test_timeline_wheel_direction import wheel
    view = _timeline(_project())
    try:
        _full(view, dpr)
        view._static_full_seconds = .012
        wheel(view, angle=(0, -18))
        wheel(view, angle=(0, -18))
        _picture(view, dpr)
        base = view._static_timeline_cache[3]
        assert base[3] > 0 and base[0] < view.visible_start_ms
        for delta in (-18, 18, 18):
            wheel(view, angle=(0, delta))
            _picture(view, dpr)
            assert view._last_paint_stats['static_cache_hit']
            expected = (view.visible_start_ms-base[0]) * (base[2]-view.TRACK_HEADER_WIDTH) * dpr / base[1]
            assert abs(view._last_paint_stats['static_shift_px'] - expected) <= .5
        view.set_selected('c8')
        _picture(view, dpr)
        view._settle_static_pan()
        settled = _picture(view, dpr)
        assert view._static_timeline_cache[3][3] == 0
        assert settled == _full(view, dpr)
    finally:
        view.close()


def test_layout_cache_reuse_and_dpi_change(timeline):
    from tests.test_timeline_static_damage import _full
    _full(timeline, 1.)
    hits, misses = timeline._text_layout_hits, timeline._text_layout_misses
    _full(timeline, 1.)
    assert timeline._text_layout_hits > hits and timeline._text_layout_misses == misses
    _full(timeline, 1.75)
    assert timeline._text_layout_misses > misses


def test_present_exception_releases_painter_even_with_retained_traceback(timeline, monkeypatch):
    from PySide6.QtGui import QPixmap, QPainter
    from twobyteasr.studio import studio_timeline
    target = QPixmap(80, 40)
    monkeypatch.setattr(studio_timeline, 'QPainter', lambda _: QPainter(target))
    def fail(painter, *_args):
        assert painter.isActive()
        raise ValueError('layer failed')
    monkeypatch.setattr(timeline, '_draw_timeline_layers', fail)
    with pytest.raises(ValueError, match='layer failed') as error:
        timeline._paint_timeline_present(None, target, 0, None, 1.)
    assert error.traceback and not target.paintingActive()


@pytest.mark.parametrize('reason', [QEvent.FocusOut, QEvent.UngrabMouse, QEvent.WindowDeactivate, 'hide'])
def test_mask_lost_pointer_discards_vector_and_late_release(monkeypatch, reason):
    from types import SimpleNamespace
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QTransform
    from PySide6.QtWidgets import QWidget
    from twobyteasr.studio import object_mask_panel
    from twobyteasr.studio.object_mask_ui import MaskCanvas
    app = QApplication.instance() or QApplication([])
    video = QWidget()
    video.resize(300, 180)
    commits = []
    owner = SimpleNamespace(
        page=SimpleNamespace(video=video), tool='rect', editable=lambda **kwargs: True,
        mapping=lambda: (QRectF(video.rect()), QTransform()), defer_paint=lambda: None,
        commit_shape=lambda shape, **kwargs: commits.append(shape),
    )
    monkeypatch.setattr(object_mask_panel, 'CanvasDock', lambda *_: SimpleNamespace(set_hot=lambda *_: False))
    canvas = MaskCanvas(owner)
    canvas.resize(video.size())
    video.show()
    canvas.show()
    app.processEvents()
    try:
        QTest.mousePress(canvas, Qt.LeftButton, pos=QPoint(30, 20))
        QTest.mouseMove(canvas, QPoint(100, 80))
        assert canvas.start and canvas.end != canvas.start
        interrupt(canvas, reason)
        QTest.mouseRelease(canvas, Qt.LeftButton, pos=QPoint(100, 80))
        assert not canvas.start and not canvas.drag_timer.isActive()
        assert not commits
    finally:
        video.close()
        video.deleteLater()
        app.processEvents()
