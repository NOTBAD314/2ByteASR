"""The length of a transition by hand (user, 2026-12-17): its ends on the timeline, and the strip in the panel."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QUndoStack, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, VideoClip, VideoTrack
from twobyteasr.studio.transition_seam_strip import typed
from twobyteasr.timeline.studio_media_pool import sync_linked_av_contract
from twobyteasr.timeline.studio_transitions import set_transition, transition_records

FRAME = 40          # the project runs at 25 frames a second


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def project():
    p = SubtitleProject(media=StudioMedia(path='test.mp4', duration_ms=30000, width=320, height=180))
    p.validate()
    p.render_settings['fps'] = 25
    asset = p.media_pool[0]
    asset.offline = False
    p.video_tracks.append(VideoTrack('V2', '剪辑', clips=[VideoClip('a', asset.asset_id, 3000, 7000, 1000, 5000),
                                                        VideoClip('b', asset.asset_id, 9000, 13000, 5000, 9000)], z_index=1))
    sync_linked_av_contract(p)
    return p


@pytest.fixture
def page(app):
    """A page's parts that a transition needs: timeline, undo history and the section in the tool panel."""
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    from twobyteasr.studio import studio_transition_ui as ui
    timeline = WaveformTimeline()
    timeline.thumbnail_requests_enabled = False
    timeline.resize(1200, 560)
    p = project()
    timeline.set_project(p)
    timeline.set_visible_window(0, 10000)
    timeline.show()
    panel = QWidget()
    panel.resize(330, 420)
    page = SimpleNamespace(project=p, timeline=timeline, undo_stack=QUndoStack(), save_state=QLabel(), panel=panel,
                           _sync_multitrack_preview_at=lambda ms: None, _schedule_autosave=lambda *a: None, _seek=lambda seconds: None,
                           context_drawer=SimpleNamespace(setCurrentIndex=lambda index: None), video_transform_tab_index=0)
    ui.create_inspector(page, QVBoxLayout(panel))
    timeline.transition_selected.connect(lambda key: ui.show_properties(page, key))
    timeline.transition_length_preview.connect(lambda key, ms: ui.show_length(page, key, ms))
    timeline.transition_length_committed.connect(lambda key, ms: ui.set_length(page, key, ms))
    panel.show()
    app.processEvents()
    yield page
    panel.close()
    timeline.close()


def length(page):
    return transition_records(page.project)[0]['duration_ms']


def place(page):
    return page.timeline._transition_rects()[0][1]


def drag(timeline, start, by):
    start = QPoint(round(start.x()), round(start.y()))
    QTest.mousePress(timeline, Qt.LeftButton, Qt.NoModifier, start)
    for part in (.4, 1.):
        at = QPointF(start) + QPointF(by * part, 0)
        timeline.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, at, at, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    return start + QPoint(round(by), 0)


def test_dragging_an_end_changes_both_sides_of_the_cut_in_whole_frames(page):
    timeline, strip = page.timeline, page.transition_length.strip
    set_transition(page.project, 'video', 'V2', 'a', 'b', duration_ms=800)
    before = [(c.timeline_in_ms, c.timeline_out_ms) for c in page.project.video_tracks[1].clips]
    rect = place(page)
    grip = QPointF(rect.right() - 3, rect.center().y())
    timeline.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, grip, grip, Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    assert timeline.cursor().shape() == Qt.SizeHorCursor
    end = drag(timeline, grip, 60)
    live = timeline._transition_drag['value']
    assert live > 800 and live % FRAME == 0 and length(page) == 800          # nothing kept yet
    assert strip.value() == live                                            # the panel follows
    shown = place(page)
    cut = timeline._time_to_x(5000)
    assert shown.center().x() == pytest.approx(cut, abs=1.5)                 # the cut stays in the middle
    QTest.mouseRelease(timeline, Qt.LeftButton, Qt.NoModifier, end)
    assert length(page) == live and page.undo_stack.count() == 1
    assert before == [(c.timeline_in_ms, c.timeline_out_ms) for c in page.project.video_tracks[1].clips]
    page.undo_stack.undo()
    assert length(page) == 800 and strip.value() == 800


def test_a_drag_ends_where_the_material_ends_and_esc_gives_it_up(page):
    from twobyteasr.timeline.studio_transitions import longest
    timeline = page.timeline
    item = set_transition(page.project, 'video', 'V2', 'a', 'b', duration_ms=800)
    rect = place(page)
    drag(timeline, QPointF(rect.left() + 3, rect.center().y()), -900)
    assert timeline._transition_drag['value'] == longest(page.project, item) == 4000
    assert timeline.cancel_selection_gesture() and length(page) == 800 and page.undo_stack.count() == 0
    assert timeline._transition_drag is None and page.transition_length.value() == 800


def test_a_fade_moves_only_its_free_end(page):
    timeline = page.timeline
    item = set_transition(page.project, 'video', 'V2', right_clip_id='a', edge='in', duration_ms=800)
    rect = place(page)
    from twobyteasr.studio.transition_length import side_at
    assert side_at(timeline, item, QPointF(rect.left() + 2, rect.center().y())) == ''
    end = drag(timeline, QPointF(rect.right() - 2, rect.center().y()), 50)
    QTest.mouseRelease(timeline, Qt.LeftButton, Qt.NoModifier, end)
    record = transition_records(page.project)[0]
    assert record['duration_ms'] > 800 and record['start_ms'] == 1000


def test_a_click_only_chooses_and_a_locked_lane_stays(page):
    timeline = page.timeline
    item = set_transition(page.project, 'video', 'V2', 'a', 'b', duration_ms=800)
    rect = place(page)
    QTest.mouseClick(timeline, Qt.LeftButton, Qt.NoModifier, QPoint(round(rect.right() - 3), round(rect.center().y())))
    assert timeline.selected_transition_id == item['id'] and page.undo_stack.count() == 0 and timeline._transition_drag is None
    assert page.transition_properties.isVisible() and page.transition_length.value() == 800
    page.project.video_tracks[1].locked = True
    from twobyteasr.studio.transition_length import side_at
    assert side_at(timeline, item, QPointF(rect.right() - 3, rect.center().y())) == ''


def wheel(strip, notches, modifiers=Qt.NoModifier, at=None):
    at = QPointF(strip.width() / 2, 30) if at is None else at
    where = QPointF(strip.mapToGlobal(at.toPoint()))
    event = QWheelEvent(at, where, QPoint(), QPoint(0, 120 * notches), Qt.NoButton, modifiers, Qt.NoScrollPhase, False)
    strip.wheelEvent(event)
    return event.isAccepted()


def hover(strip, at):
    strip.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, at, QPointF(strip.mapToGlobal(at.toPoint())), Qt.NoButton, Qt.NoButton,
                                     Qt.NoModifier))


def chosen(page, **options):
    from twobyteasr.studio.studio_transition_ui import show_properties
    item = set_transition(page.project, 'video', 'V2', 'a', 'b', **dict(dict(duration_ms=800), **options))
    show_properties(page, item['id'])
    QApplication.processEvents()
    return page.transition_length.strip


def test_the_wheel_turns_frames_over_the_strip_as_one_step(page):
    strip = chosen(page)
    assert not wheel(strip, 1) and strip.value() == 800        # scrolling the panel past the strip changes nothing
    hover(strip, QPointF(strip.width() / 2, 30))
    assert wheel(strip, 1) and wheel(strip, 1) and wheel(strip, -1)
    assert strip.value() == 800 + FRAME and length(page) == 800
    wheel(strip, 1, Qt.ShiftModifier)
    assert strip.value() == 800 + 11 * FRAME
    QTest.qWait(450)
    assert length(page) == 800 + 11 * FRAME and page.undo_stack.count() == 1


def test_the_sides_of_the_strip_are_dragged(page):
    strip = chosen(page)
    frame = strip._frame()
    start = QPoint(round(frame.left()), round(frame.center().y()))
    QTest.mousePress(strip, Qt.LeftButton, Qt.NoModifier, start)
    at = QPointF(start) - QPointF(20, 0)
    strip.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, at, at, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    live = strip.value()
    assert live > 800 and live % FRAME == 0 and length(page) == 800
    assert strip._frame().left() == pytest.approx(at.x(), abs=strip._scale() * FRAME)       # it follows the pointer
    QTest.mouseRelease(strip, Qt.LeftButton, Qt.NoModifier, at.toPoint())
    assert length(page) == live and page.undo_stack.count() == 1


def test_typing_a_length(page):
    strip = chosen(page)
    QTest.mouseDClick(strip, Qt.LeftButton, Qt.NoModifier, strip._pill().center().toPoint())
    assert strip._editor.text() == '0.80' and strip._editor.selectedText() == '0.80'
    QTest.keyClicks(strip._editor, '1.2')
    QTest.keyClick(strip._editor, Qt.Key_Return)
    assert length(page) == 1200 and strip._editor is None
    strip.setFocus()
    QTest.keyClick(strip, Qt.Key_6)
    QTest.keyClicks(strip._editor, '00')
    QTest.keyClick(strip._editor, Qt.Key_Return)
    assert length(page) == 600
    QTest.keyClick(strip, Qt.Key_9)
    QTest.keyClick(strip._editor, Qt.Key_Escape)
    assert length(page) == 600 and strip._editor is None
    assert [typed(value, FRAME) for value in ('0.5', '0,5', '1.5 秒', '12帧', '12 f', '500ms', '350', '', 'x', '0')] == [
        500, 500, 1500, 480, 480, 500, 350, None, None, None]


def test_the_longest_is_said(page):
    strip = chosen(page, duration_ms=4000)
    assert strip.at_most() and '最长' in page.transition_length.hint.text()
    hover(strip, QPointF(strip.width() / 2, 30))
    wheel(strip, 3)
    assert strip.value() == 4000
    QTest.qWait(450)
    assert page.undo_stack.count() == 0


@pytest.mark.parametrize('edge', ('seam', 'in', 'out'))
@pytest.mark.parametrize('duration', (40, 800, 4000))
def test_the_strip_paints_every_kind(page, edge, duration):
    from twobyteasr.studio.studio_transition_ui import show_properties
    clips = dict(seam=('a', 'b'), **{'in': ('', 'a'), 'out': ('b', '')})[edge]
    item = set_transition(page.project, 'video', 'V2', *clips, edge, duration)
    show_properties(page, item['id'])
    QApplication.processEvents()
    strip = page.transition_length.strip
    image = strip.grab().toImage()
    frame = strip._frame()
    assert 0 <= frame.left() < frame.right() <= strip.width() and not image.isNull()
    number = strip._pill()
    assert 0 <= number.left() and number.right() <= strip.width() + 1
    if duration >= 800:
        assert frame.width() > strip.width() * .25          # magnified to a size that can be taken hold of


def test_the_cut_panel_shares_the_strip(app):
    """动效 › 过渡 › the chosen cut: the same strip instead of a slider and a number box."""
    import inspect
    from twobyteasr.studio import effects_library_ui
    source = inspect.getsource(effects_library_ui)
    assert 'TransitionLength(self)' in source and 'fxSeamDuration' not in source
