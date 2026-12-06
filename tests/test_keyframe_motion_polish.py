"""2026-12-04 keyframe panel polish: speed-graph handles, 60 fps preview, dominant-axis handles,
the narrow side panel and three interface details."""
import math

import pytest

from .test_w2e_object_mask_and_tracking import movie, studio_masks, await_gui  # noqa: F401  (fixtures)
from .test_keyframe_motion_tools import keyed_panel  # noqa: F401  (fixture)
from .test_keyframe_motion_phase3 import graph_panel, _curve, _move, _spots  # noqa: F401
from .test_keyframe_motion_capture import _clipped_texts, _overlaps


def _keys(panel, clip, **curves):
    clip.effects = dict(clip.effects, video_keyframes=curves)
    panel.invalidate()
    await_gui(lambda: panel.effects_ref is clip.effects)


def test_speed_graph_handles_drag_sideways_and_set_the_bezier_x1_x2(graph_panel):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from twobyteasr.timeline import easing
    page, panel, clip = graph_panel
    plot = panel.curve
    panel.graph_modes['speed'].click()
    spots = _spots(plot)
    assert list(spots) == [(0, 'out')] and '左右拖动手柄' in plot.toolTip()
    width, height = page.project.media.width, page.project.media.height
    level = math.hypot(.4 / .4 * width, .2 / .4 * height)             # a linear segment: one speed throughout
    spot = spots[(0, 'out')]
    assert spot.x() == pytest.approx(plot._x(400 / 3), abs=.5) and spot.y() == pytest.approx(plot._y(level), abs=.5)
    undo = page.undo_stack.index()
    QTest.mousePress(plot, Qt.LeftButton, pos=spot.toPoint())
    target = QPoint(round(plot._x(300)), 3)                           # far above: the height is ignored
    _move(plot, target)
    assert plot.pending and plot.pending[0] != 'linear'               # the graph answers at once
    assert panel.influence.sliders['out'].value() == 75               # and so does the 出 slider beside it
    await_gui(lambda: not panel.live.timer.isActive(), seconds=2)
    assert page.undo_stack.index() == undo and _curve(clip) == 'linear'      # shown, not written, while held
    QTest.mouseRelease(plot, Qt.LeftButton, pos=target)
    assert page.undo_stack.index() == undo + 1                        # one drag, one undo step
    x1, y1, x2, y2 = easing.handles(_curve(clip))
    assert x1 == pytest.approx(.75, abs=.01)                          # the reach is x1 ...
    assert (y1, x2, y2) == pytest.approx((1 / 3, 2 / 3, 2 / 3), abs=1e-3)    # ... and nothing else moved
    assert _curve(clip, 'position_y') == _curve(clip)                 # X and Y share the curve
    assert _spots(plot)[(0, 'out')].x() == pytest.approx(plot._x(300), abs=1.5)   # the handle is where it was left
    # A flat (eased) handle stays flat: only its reach changes. 入 hangs from the next key.
    _keys(panel, clip, position_x=[[0, .2, 'bezier:0.5,0,0.5,1'], [400, .6, 'linear'], [800, .6, 'linear']],
          position_y=[[0, .5, 'bezier:0.5,0,0.5,1'], [400, .3, 'linear'], [800, .3, 'linear']])
    panel.seek(400)
    await_gui(lambda: panel.ms == 400)
    spots = _spots(plot)
    assert (0, 'in') in spots and spots[(0, 'in')].x() == pytest.approx(plot._x(200), abs=.5)
    QTest.mousePress(plot, Qt.LeftButton, pos=spots[(0, 'in')].toPoint())
    _move(plot, QPoint(round(plot._x(80)), 40))
    QTest.mouseRelease(plot, Qt.LeftButton, pos=QPoint(round(plot._x(80)), 40))
    assert easing.handles(_curve(clip)) == pytest.approx((.5, 0., .2, 1.), abs=.01)
    # Neither side can be pulled onto its own key (the speed there would have no limit).
    QTest.mousePress(plot, Qt.LeftButton, pos=_spots(plot)[(0, 'in')].toPoint())
    _move(plot, QPoint(round(plot._x(400)) + 30, 40))
    QTest.mouseRelease(plot, Qt.LeftButton, pos=QPoint(round(plot._x(400)) + 30, 40))
    assert easing.handles(_curve(clip))[2] == pytest.approx(.95, abs=1e-3)
    # Double-click: that side back to linear, in the speed graph too.
    QTest.mouseDClick(plot, Qt.LeftButton, pos=_spots(plot)[(0, 'in')].toPoint())
    assert easing.handles(_curve(clip))[2:] == pytest.approx((2 / 3, 2 / 3), abs=1e-3)


def test_a_drag_redraws_the_frame_on_screen_every_16_ms_and_writes_once(graph_panel):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from twobyteasr.studio import keyframe_live_preview
    page, panel, clip = graph_panel
    assert keyframe_live_preview.FRAME_MS == 16 and panel.live.timer.interval() == 16
    plot, scene = panel.curve, page.video_compositor
    page._sync_video_compositor(int(page.timeline.playhead_ms))        # the frame on screen
    composed = []
    original = scene.set_composition
    scene.set_composition = lambda layers, **options: (composed.append(len(layers)), original(layers, **options))[1]
    try:
        spot = _spots(plot)[(0, 'out')]
        undo, before = page.undo_stack.index(), (panel.live.reused, panel.live.composed)
        QTest.mousePress(plot, Qt.LeftButton, pos=spot.toPoint())
        for step in range(1, 9):
            _move(plot, spot.toPoint() + QPoint(step * 4, -step * 3))
            await_gui(lambda: not panel.live.timer.isActive(), seconds=2)
        assert page.undo_stack.index() == undo                          # nothing written while held
        assert panel.live.reused - before[0] == 8 and panel.live.composed == before[1]
        assert not composed                                             # no decoder was asked for anything
        assert scene._layers[0]['effects']['video_keyframes']['position_x'][0][2] == plot.pending[0]
        QTest.mouseRelease(plot, Qt.LeftButton, pos=spot.toPoint() + QPoint(32, -24))
        assert page.undo_stack.index() == undo + 1 and composed            # written once; the frame is composed again
        assert not page._video_effects_preview_overrides
        # Changes inside one frame are merged: only the newest is drawn.
        spot = _spots(plot)[(0, 'out')]
        reused = panel.live.reused
        QTest.mousePress(plot, Qt.LeftButton, pos=spot.toPoint())
        for step in range(1, 6):
            _move(plot, spot.toPoint() + QPoint(step * 2, 0))
        assert panel.live.reused == reused + 1 and panel.live.queued is not None
        await_gui(lambda: not panel.live.timer.isActive(), seconds=2)
        assert panel.live.reused == reused + 2
        QTest.mouseRelease(plot, Qt.LeftButton, pos=spot.toPoint() + QPoint(10, 0))
    finally:
        scene.set_composition = original


def test_position_handles_hang_from_the_axis_that_moves_more(graph_panel):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from twobyteasr.timeline import easing
    page, panel, clip = graph_panel
    plot = panel.curve
    assert plot.handle_axis(panel.lane, 0) is panel.lane                 # .4 × 144 px across, .2 × 88 px down: X
    # Mostly vertical: X barely moves, so its line is flat and could only be dragged sideways.
    _keys(panel, clip, position_x=[[0, .50, 'linear'], [400, .52, 'linear'], [800, .9, 'linear']],
          position_y=[[0, .2, 'linear'], [400, .8, 'linear'], [800, .8, 'linear']])
    panel.seek(0)
    await_gui(lambda: panel.ms == 0)
    lane = panel.lane
    assert plot.handle_axis(lane, 0) is lane.partner and plot.handle_axis(lane, 1) is lane   # per segment
    spot = _spots(plot)[(0, 'out')]
    assert spot.x() == pytest.approx(plot._x(400 / 3), abs=.5) and spot.y() == pytest.approx(plot._y(.2 + .6 / 3), abs=.5)
    QTest.mousePress(plot, Qt.LeftButton, pos=spot.toPoint())
    target = QPoint(round(plot._x(100)), round(plot._y(.65)))            # .65 on the Y line: 3/4 of its way
    _move(plot, target)
    QTest.mouseRelease(plot, Qt.LeftButton, pos=target)
    x1, y1 = easing.handles(_curve(clip, 'position_y'))[:2]
    assert x1 == pytest.approx(.25, abs=.02) and y1 == pytest.approx(.75, abs=.03)
    assert _curve(clip) == _curve(clip, 'position_y')                    # still one curve for both axes
    # Equal travel in pixels: X wins the tie.
    width, height = page.project.media.width, page.project.media.height
    _keys(panel, clip, position_x=[[0, .2, 'linear'], [400, .2 + 44 / width, 'linear']],
          position_y=[[0, .2, 'linear'], [400, .2 + 44 / height, 'linear']])
    assert plot.handle_axis(panel.lane, 0) is panel.lane


def _narrow_card(keyed_panel):
    page, panel, clip = keyed_panel
    _keys(panel, clip, position_x=[[0, .3, 'bezier:0.34,1.56,0.64,1'], [400, .7, 'ease-in'], [800, .5, 'linear']],
          position_y=[[0, .4, 'bezier:0.34,1.56,0.64,1'], [400, .6, 'ease-in'], [800, .5, 'linear']],
          rotation=[[0, 0., 'hold'], [600, 45., 'linear']])
    index = next(i for i, lane in enumerate(panel.rows) if lane.field and lane.field.key == 'position_x')
    panel.selector.setCurrentIndex(index)
    await_gui(lambda: panel.lane.field.key == 'position_x' and panel.modifier.isVisible())
    panel.seek(400)
    await_gui(lambda: panel.ms == 400)
    panel.modifier.kind_buttons['elastic'].click()
    return page, panel, page.video_keyframe_card


def _layout_problems(panel, card):
    from PySide6.QtWidgets import QWidget
    problems = _clipped_texts(card) + _overlaps(card)
    for child in panel.findChildren(QWidget):                # nothing sticks out of the card either
        if child.isVisible() and child.width() > 0:
            right = child.mapTo(card, child.rect().topRight()).x()
            if right > card.width():
                problems.append(f'{child.objectName() or type(child).__name__} ends {right - card.width()} px outside')
    return problems


def test_the_keyframe_card_fits_the_side_panel_at_its_narrowest(keyed_panel):
    """The real window: the side panel dragged down to its 360 px minimum."""
    from PySide6.QtWidgets import QApplication
    page, panel, card = _narrow_card(keyed_panel)
    sizes = page.upper_splitter.sizes()
    page.upper_splitter.setSizes([sizes[0], sizes[1] + sizes[2] - 360, 360])
    await_gui(lambda: page.context_panel.width() <= 362 and panel.compact, seconds=3)
    for _ in range(4):
        QApplication.processEvents()
    assert page.context_panel.width() <= 362 and panel.width() < panel.COMPACT_BELOW
    assert _layout_problems(panel, card) == []
    # Two rows of easing and two rows of fields, not one squeezed row each.
    tops = sorted({button.mapTo(panel, button.rect().topLeft()).y() for button in panel.ease_buttons})
    middle = lambda widget: widget.mapTo(panel, widget.rect().center()).y()
    assert len(tops) == 2 and abs(middle(panel.preset_button) - middle(panel.ease_buttons[3])) <= 1
    assert panel.value.mapTo(panel, panel.value.rect().topLeft()).y() > panel.time_edit.mapTo(
        panel, panel.time_edit.rect().topLeft()).y()
    assert [bool(tick.text()) for tick in panel.ruler_labels] == [True, False, True]
    panel.set_graph_mode('speed')
    panel.expand_button.click()
    for _ in range(4):
        QApplication.processEvents()
    assert _layout_problems(panel, card) == []
    panel.expand_button.click()
    panel.set_graph_mode('value')
    # Wide again: one row each, three ruler ticks.
    page.upper_splitter.setSizes([sizes[0], sizes[1] + sizes[2] - 480, 480])
    await_gui(lambda: not panel.compact, seconds=3)
    for _ in range(4):
        QApplication.processEvents()
    assert len({button.mapTo(panel, button.rect().topLeft()).y() for button in panel.ease_buttons}) == 1
    assert all(tick.text() for tick in panel.ruler_labels) and _layout_problems(panel, card) == []


@pytest.mark.parametrize('width', [320, 340, 360])
def test_the_keyframe_card_fits_a_narrow_column(keyed_panel, width):
    """Narrower than the window allows today: the column the card sits in forced to 320–360 px."""
    from PySide6.QtWidgets import QApplication
    page, panel, card = _narrow_card(keyed_panel)
    card.parentWidget().setFixedWidth(width)
    for _ in range(6):
        QApplication.processEvents()
    assert card.width() <= width and panel.compact
    assert _layout_problems(panel, card) == []
    assert panel.strip.width() <= card.width() and panel.curve.width() <= card.width()


def test_collapse_icon_influence_divider_greyed_tools_and_anchor_grid(keyed_panel):
    from PySide6.QtGui import QIcon
    from twobyteasr.studio.keyframe_tools import ALT_TIP, AnchorGrid, tool_icon
    page, panel, clip = keyed_panel
    # (a) The collapse picture is a bar with two arrows, not two chevrons crossing like a close mark:
    # the middle row is inked from edge to edge, and the corners (where an × has ink) are empty.
    def ink(kind, x, y):
        image = tool_icon(kind, '#ffffff', 16).pixmap(32, 32).toImage()
        return image.pixelColor(x, y).alpha()
    assert all(ink('collapse', x, 16) > 100 for x in range(6, 27))
    assert all(ink('collapse', x, y) == 0 for x, y in ((3, 3), (28, 3), (3, 28), (28, 28), (7, 7), (24, 24)))
    assert tool_icon('collapse').pixmap(32, 32).toImage() != tool_icon('expand').pixmap(32, 32).toImage()
    assert panel.expand_button.toolTip() == '放大曲线图'
    panel.expand_button.click()
    assert panel.expand_button.toolTip() == '收起曲线图' == panel.expand_button.accessibleName()
    panel.expand_button.click()
    # (b) 出 … % | 入: a divider with room on both sides, and the Alt hint on every part of the row.
    row = panel.influence
    panel.seek(500)
    await_gui(lambda: panel.ms == 500 and row.sliders['out'].isEnabled())
    gap = row.captions['in'].geometry().left() - row.labels['out'].geometry().right()
    assert 10 <= gap <= 14 and row.divider.isVisible()
    assert row.labels['out'].geometry().right() < row.divider.geometry().left() < row.captions['in'].geometry().left()
    for side in ('out', 'in'):
        assert all(ALT_TIP in widget.toolTip() for widget in (row.sliders[side], row.labels[side], row.captions[side]))
    # (c) Tools that cannot be used are grey and say why.
    assert panel.clipboard is None and not panel.paste_button.isEnabled()
    assert '现在不能用：还没有复制过关键帧' in panel.paste_button.toolTip()
    assert '还没有复制过缓动' in panel.ease_paste_button.toolTip()
    normal = panel.paste_button.icon().pixmap(36, 36, QIcon.Normal).toImage()
    grey = panel.paste_button.icon().pixmap(36, 36, QIcon.Disabled).toImage()
    peak = lambda image: max(image.pixelColor(x, y).alpha() for x in range(image.width()) for y in range(image.height()))
    assert peak(normal) > 200 and 30 < peak(grey) < 110
    panel.copy_button.click()
    assert panel.paste_button.isEnabled() and '现在不能用' not in panel.paste_button.toolTip()
    panel.seek(300)
    await_gui(lambda: panel.ms == 300)
    assert not panel.copy_button.isEnabled() and '播放头不在关键帧上' in panel.copy_button.toolTip()
    # The 3×3 grid lights the dot the anchor is on and none anywhere else.
    grid = AnchorGrid()
    grid.set_anchor(1., 0.)
    assert grid.lit_index() == 2 and '右上角' in grid.tip_for(2) and '现在就在这里' in grid.tip_for(2)
    assert grid.tip_for(4) == '锚点放到中心：画面位置保持不动'
    grid.set_anchor(.37, .5)
    assert grid.lit_index() is None and '自订位置（X 37% · Y 50%）' in grid.tip_for(None)
    assert [grid.tip_for(index).split('：')[0][4:] for index in range(9)] == [
        '左上角', '上边中点', '右上角', '左边中点', '中心', '右边中点', '左下角', '下边中点', '右下角']
