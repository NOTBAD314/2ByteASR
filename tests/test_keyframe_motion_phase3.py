"""2026-12-04 keyframe motion tools, Phase 3: graph handles, speed graph, expand, viewport padding."""
import math

import pytest

from .test_w2e_object_mask_and_tracking import movie, studio_masks, await_gui  # noqa: F401  (fixtures)
from .test_keyframe_motion_tools import keyed_panel  # noqa: F401  (fixture)


@pytest.fixture
def graph_panel(keyed_panel):
    page, panel, clip = keyed_panel
    clip.effects = dict(clip.effects, video_keyframes={
        'position_x': [[0, .2, 'linear'], [400, .6, 'linear'], [800, .6, 'linear']],
        'position_y': [[0, .5, 'linear'], [400, .3, 'linear'], [800, .3, 'linear']]})
    panel.invalidate()
    index = next(i for i, lane in enumerate(panel.rows) if lane.field and lane.field.key == 'position_x')
    panel.selector.setCurrentIndex(index)
    await_gui(lambda: panel.lane.field.key == 'position_x')
    panel.seek(0)
    await_gui(lambda: panel.ms == 0)
    return page, panel, clip


def _curve(clip, field='position_x', index=0):
    return clip.effects['video_keyframes'][field][index][2]


def _spots(plot):
    plot.grab()                      # paints, which also lays out the handles
    return {(segment, side): spot for segment, side, spot in plot.handle_spots}


def _move(plot, point, modifiers=None):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    local = QPointF(point)
    event = QMouseEvent(QEvent.MouseMove, local, plot.mapToGlobal(local), Qt.NoButton, Qt.LeftButton,
                        modifiers or Qt.NoModifier)
    QApplication.sendEvent(plot, event)


def test_dragging_a_handle_reshapes_the_curve_past_the_key_range_in_one_undo_step(graph_panel):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from twobyteasr.timeline import easing
    page, panel, clip = graph_panel
    plot = panel.curve
    spots = _spots(plot)
    assert list(spots) == [(0, 'out')]                         # first key: only its leaving handle
    spot = spots[(0, 'out')]
    assert spot.x() == pytest.approx(plot._x(400 / 3), abs=.5) and spot.y() == pytest.approx(plot._y(.2 + .4 / 3), abs=.5)
    undo = page.undo_stack.index()
    QTest.mousePress(plot, Qt.LeftButton, pos=spot.toPoint())
    target = QPoint(round(plot._x(100)), round(plot._y(1.3)))  # far above the 0.6 key (off the widget): overshoot
    _move(plot, target)
    assert plot.pending and page.undo_stack.index() == undo   # the graph redraws before anything is written
    await_gui(lambda: not panel.live.timer.isActive(), seconds=2)
    assert page.undo_stack.index() == undo and _curve(clip) == 'linear'      # shown, not written, while held
    shown = page._multitrack_preview_layers(int(page.timeline.playhead_ms))[0]['effects']['video_keyframes']
    assert shown['position_x'][0][2] == plot.pending[0] == shown['position_y'][0][2]
    _move(plot, target + QPoint(0, -2))
    await_gui(lambda: not panel.live.timer.isActive(), seconds=2)
    QTest.mouseRelease(plot, Qt.LeftButton, pos=target + QPoint(0, -2))
    assert page.undo_stack.index() == undo + 1                 # one drag, one undo step
    assert not page._video_effects_preview_overrides
    x1, y1, x2, y2 = easing.handles(_curve(clip))
    assert x1 == pytest.approx(.25, abs=.02) and y1 > 2.6 and (x2, y2) == pytest.approx((2 / 3, 2 / 3), abs=1e-3)
    assert _curve(clip, 'position_y') == _curve(clip)          # X and Y share the curve
    assert [p[1] for p in clip.effects['video_keyframes']['position_x']] == [.2, .6, .6]
    plot.grab()                                                # the view fits again once the drag ends
    top = plot.view[2]
    peak = max(page._multitrack_preview_layers(ms)[0]['transform']['position_x'] for ms in range(0, 400, 10))
    assert peak > .6 and top > peak                            # the overshoot is in view, not clipped
    # Shift: horizontal only.
    spot = _spots(plot)[(0, 'out')]
    QTest.mousePress(plot, Qt.LeftButton, pos=spot.toPoint())
    _move(plot, QPoint(round(plot._x(200)), round(plot._y(.1))), Qt.ShiftModifier)
    QTest.mouseRelease(plot, Qt.LeftButton, pos=QPoint(round(plot._x(200)), round(plot._y(.1))))
    shifted = easing.handles(_curve(clip))
    assert shifted[0] == pytest.approx(.5, abs=.02) and shifted[1] == pytest.approx(y1, abs=1e-4)
    # Double-click puts that side back to linear.
    spot = _spots(plot)[(0, 'out')]
    QTest.mouseDClick(plot, Qt.LeftButton, pos=spot.toPoint())
    assert _curve(clip) == 'linear'
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert easing.handles(_curve(clip))[1] == pytest.approx(y1, abs=1e-4)


def test_a_key_in_the_middle_shows_both_handles_and_y_is_limited(graph_panel):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from twobyteasr.timeline import easing
    page, panel, clip = graph_panel
    panel.seek(400)
    await_gui(lambda: panel.ms == 400)
    plot = panel.curve
    spots = _spots(plot)
    assert set(spots) == {(400, 'out'), (0, 'in')}             # 入 belongs to the segment that starts at 0
    QTest.mousePress(plot, Qt.LeftButton, pos=spots[(0, 'in')].toPoint())
    _move(plot, QPoint(round(plot._x(300)), plot.height() * 40))  # far below the widget
    QTest.mouseRelease(plot, Qt.LeftButton, pos=QPoint(round(plot._x(300)), plot.height() * 40))
    assert easing.handles(_curve(clip))[3] == easing.Y_LIMIT[0]
    # A flat segment (0.6 → 0.6) only takes horizontal changes.
    spot = spots[(400, 'out')]
    QTest.mousePress(plot, Qt.LeftButton, pos=_spots(plot)[(400, 'out')].toPoint())
    _move(plot, QPoint(round(plot._x(600)), 5))
    QTest.mouseRelease(plot, Qt.LeftButton, pos=QPoint(round(plot._x(600)), 5))
    assert easing.handles(_curve(clip, index=1))[:2] == pytest.approx((.5, 1 / 3), abs=.02)
    assert spot is not None


def test_speed_graph_expand_button_and_padding_around_physics(graph_panel):
    from twobyteasr.studio.keyframe_graph import COMPACT, EXPANDED, speed_at
    from twobyteasr.studio.video_keyframe_editor import MODIFIERS
    page, panel, clip = graph_panel
    plot = panel.curve
    assert speed_at([[0, 0., 'ease-in'], [1000, 2., 'linear']], 500) == pytest.approx(2.)   # 2·f·Δv/Δt at f=.5
    assert speed_at([[0, 0., 'hold'], [1000, 2., 'linear']], 500) == 0.
    panel.graph_modes['speed'].click()
    assert plot.mode == 'speed' and panel.curve_title.text() == '位置 · 速度曲线'
    plot.grab()
    width, height = page.project.media.width, page.project.media.height
    expected = math.hypot(.4 / .4 * width, .2 / .4 * height)
    assert plot.peak_text == f'最快 {expected:.0f} px/s'
    panel.graph_modes['value'].click()
    assert plot.mode == 'value' and panel.graph_modes['value'].isChecked()
    assert plot.height() == COMPACT and panel.expand_button.toolTip() == '放大曲线图'
    panel.expand_button.click()
    assert plot.height() == EXPANDED and panel.expand_button.toolTip() == '收起曲线图'
    # 回弹 drawn dashed: the view pads so the swing is never cut off.
    clip.effects = dict(clip.effects, **{MODIFIERS: {'position': {'kind': 'elastic', 'amplitude': 3., 'frequency': 1.,
                                                                  'decay': 1.}}})
    panel.invalidate()
    await_gui(lambda: panel.effects_ref is clip.effects)
    plot.grab()
    low, high, top, bottom = plot.view
    stamps = [low + (high - 1 - low) * i / 99 for i in range(100)]
    swing = [value for series in panel.physics_series(panel.lane, stamps) if series for value in series]
    assert max(swing) < top and min(swing) > bottom
    assert top - max(swing) >= .19 * (max(swing) - min(swing)) / 1.0 - 1e-9 or bottom < min(swing)
    panel.expand_button.click()
    assert plot.height() == COMPACT
