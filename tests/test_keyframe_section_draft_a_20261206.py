"""2026-12-06 draft A of the 蒙版与效果关键帧 section: tight row buttons, the key detail opening
below its row, and the zoomed time view (zoom bar, Alt + wheel)."""
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from .test_w2e_object_mask_and_tracking import await_gui, drag, movie, studio_masks  # noqa: F401  (fixtures)


@pytest.fixture
def section(studio_masks):
    from twobyteasr.studio.tool_panel_pages import show_keyframe_section
    page, control = studio_masks
    track, clip = control.target[:2]
    control.set_tool('rect')
    drag(control, (22, 22), (56, 48))
    await_gui(lambda: control.selected is not None, seconds=6)
    page.object_mask_button.setChecked(False)
    effect = dict(instance='first', id='mono', params={'mix': .8},
                  source_keys={'mix': [[100, 0., 'linear'], [400, .8, 'ease-out'], [800, .3, 'linear']]})
    clip.effects = dict(clip.effects, fxStack=[effect])
    page.keyframe_page._auto_clip = None
    page._video_clip_selected(track.id, clip.id)
    editor = show_keyframe_section(page)
    await_gui(lambda: editor.isVisible() and any(row.mask for row in editor.rows)
              and any(row.group == 'effect' and row.points for row in editor.rows))
    editor.invalidate()
    return page, control, editor, clip


def _row(editor, test):
    index = next(i for i, lane in enumerate(editor.rows) if test(lane))
    entry = next(entry for entry in editor.strip.entries if entry[0] == 'lane' and entry[1] == index)
    return index, entry


def _mix(lane):
    return lane.group == 'effect' and lane.field.key == 'mix'


def test_row_buttons_sit_tight_beside_the_name(section):
    _page, _control, editor, _clip = section
    strip = editor.strip
    _, entry = _row(editor, lambda lane: lane.mask is not None)
    mask_buttons = strip.row_buttons(editor.rows[entry[1]], entry[2], entry[3])
    assert [kind for kind, _ in mask_buttons] == ['back', 'forward', 'prev', 'key', 'next']
    assert mask_buttons[-1][1].right() - mask_buttons[0][1].left() <= 80          # was spread over ~170 px
    _, entry = _row(editor, _mix)
    keys = strip.row_buttons(editor.rows[entry[1]], entry[2], entry[3])
    assert [kind for kind, _ in keys] == ['prev', 'key', 'next']
    assert keys[-1][1].right() - keys[0][1].left() <= 50
    assert keys[-1][1].right() <= strip.label_width                              # never over the keys
    _, entry = _row(editor, lambda lane: lane.group == 'range')
    assert strip.row_buttons(editor.rows[entry[1]], entry[2], entry[3]) == []    # 生效区间 takes no keys
    assert editor.keyed_button.isHidden() and not editor.ruler_labels           # filter and old ticks gone


def test_clicking_a_key_opens_its_detail_below_the_row_without_covering_others(section):
    _page, _control, editor, _clip = section
    strip = editor.strip
    assert editor.detail.isHidden() and not editor.ease_buttons[0].isVisible()
    index, entry = _row(editor, _mix)
    below = next(e for e in strip.entries if e[0] == 'lane' and e[2] > entry[2])
    QTest.mouseClick(strip, Qt.LeftButton, pos=QPoint(round(strip.coordinate(400)), entry[2] + entry[3] // 2))
    await_gui(lambda: editor.detail.isVisible() and editor.ms == 400, lambda: (editor.ms, editor.detail_token))
    assert editor.detail_token == editor.rows[index].token
    assert editor.ease_buttons[0].isVisible() and editor.influence.isVisible()
    assert editor.detail_title.text().startswith('效果 · 黑白 · 混合量 · ') and '00.40' in editor.detail_title.text()
    geometry = editor.detail.geometry()
    assert geometry.top() >= entry[2] + entry[3]                                 # below its own row
    moved = next(e for e in strip.entries if e[0] == 'lane' and e[1] == below[1])
    assert moved[2] >= geometry.bottom()                                          # the next row moved down
    assert editor.scroll.height() >= strip.minimumHeight()                        # nothing hidden inside
    # The easing buttons act on the opened key.
    editor.ease_buttons[0].click()
    await_gui(lambda: editor.lane.points[1][2] == 'linear')
    # A click on an empty stretch closes it; so does ×.
    QTest.mouseClick(strip, Qt.LeftButton, pos=QPoint(strip.width() - 14, entry[2] + entry[3] // 2))
    await_gui(lambda: editor.detail.isHidden() and editor.detail_token is None)
    QTest.mouseClick(strip, Qt.LeftButton, pos=QPoint(round(strip.coordinate(400)), entry[2] + entry[3] // 2))
    await_gui(lambda: editor.detail.isVisible())
    editor.detail_close.click()
    await_gui(lambda: editor.detail.isHidden())


def test_row_buttons_step_through_that_row_and_key_the_playhead(section):
    page, control, editor, clip = section
    index, entry = _row(editor, _mix)
    editor.seek(0)
    await_gui(lambda: editor.ms == 0)
    assert editor.row_button('next', index) and editor.ms == 100
    assert editor.row_button('next', index) and editor.ms == 400
    assert editor.row_button('prev', index) and editor.ms == 100
    editor.seek(600)
    await_gui(lambda: editor.ms == 600)
    undo = page.undo_stack.index()
    assert editor.row_button('key', index)
    assert [ms for ms, _, _ in editor.lane.points] == [100, 400, 600, 800]
    assert page.undo_stack.index() == undo + 1
    assert editor.row_button('key', index)                                       # ◆ again removes it
    assert [ms for ms, _, _ in editor.lane.points] == [100, 400, 800]
    # ◀ / ▶ on the mask row: the mask tool opens on that mask and tracks from the playhead.
    calls = []
    control.track = lambda direction: calls.append((direction, control.selected))
    mask_index, _ = _row(editor, lambda lane: lane.mask is not None)
    mask_id = editor.rows[mask_index].mask.id
    assert editor.row_button('forward', mask_index)
    await_gui(lambda: calls, lambda: (control.opened, control.frame, control.selected), seconds=6)
    assert calls == [('forward', mask_id)] and page.object_mask_button.isChecked()


def test_zoom_bar_buttons_and_alt_wheel_change_the_shown_time(section):
    _page, _control, editor, _clip = section
    strip, track = editor.strip, editor.zoom_track
    low, high = editor.bounds
    assert editor.view_range() == (low, high)
    whole = strip.coordinate(500) - strip.coordinate(400)
    editor.zoom_in.click()
    first, last = editor.view_range()
    assert last - first < high - low
    assert strip.coordinate(500) - strip.coordinate(400) > whole
    editor.zoom_fit.click()
    assert editor.view_range() == (low, high) and editor.view is None
    # Alt + wheel over the keys zooms around the pointer; a plain wheel is left to the page.
    _, entry = _row(editor, _mix)
    at = QPointF(strip.coordinate(400), entry[2] + 10)

    def wheel(modifiers, delta=120):
        event = QWheelEvent(at, strip.mapToGlobal(at), QPoint(), QPoint(0, delta), Qt.NoButton, modifiers,
                            Qt.NoScrollPhase, False)
        QApplication.sendEvent(strip, event)
        return event.isAccepted()
    assert not wheel(Qt.NoModifier) and editor.view is None
    assert wheel(Qt.AltModifier) and editor.view is not None
    first, last = editor.view_range()
    assert first <= 400 <= last and last - first < high - low
    assert abs(strip.coordinate(400) - at.x()) <= 2                              # the key stays under the pointer
    # Drag the middle of the zoom bar: the view pans with the same width.
    width = last - first
    left, right = track.thumb()
    middle = QPoint(round((left + right) / 2), track.height() // 2)
    QTest.mousePress(track, Qt.LeftButton, pos=middle)
    QTest.mouseMove(track, middle + QPoint(-40, 0))
    QTest.mouseRelease(track, Qt.LeftButton, pos=middle + QPoint(-40, 0))
    panned = editor.view_range()
    assert panned[0] < first and panned[1] - panned[0] == pytest.approx(width, abs=1)
    # Drag the right end: zooms (the left end stays).
    left, right = track.thumb()
    end = QPoint(round(right), track.height() // 2)
    QTest.mousePress(track, Qt.LeftButton, pos=end)
    QTest.mouseMove(track, end + QPoint(30, 0))
    QTest.mouseRelease(track, Qt.LeftButton, pos=end + QPoint(30, 0))
    assert editor.view_range()[0] == panned[0] and editor.view_range()[1] > panned[1]
    QTest.mouseDClick(track, Qt.LeftButton, pos=middle)
    assert editor.view is None
    # Ruler ticks follow the zoom.
    editor.set_view(300, 500)
    assert len(editor.ruler_bar.ticks()) >= 2
