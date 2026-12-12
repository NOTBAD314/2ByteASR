"""2026-12-10 (motion workbench R1-4..R1-8): the 形状 tools on the picture.

A real Studio page with a shape layer, driven with synthetic mouse and key events: the tool column
(when it shows, what a click on it does, its picture and its overlay slot), the tool keys claimed only
while a tool is on, the 选择 tool's handles (rectangle size and corner radius with its clamp, ellipse
radii, star outer / inner radius and rotation, Shift and Alt), moving a shape and choosing the topmost
one by a click, 矩形 / 椭圆 / 星形 drawing with Shift and Alt, one undo step per drag and none for a
still click, the pen cursor's badges and the one-action point tools, the hint bar's buttons while a
path is drawn, and the time one handle-drag step takes.
"""
import math
import statistics
import time

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QPushButton

from tests.test_shape_pen_editor import SQUARE, _at, _click, _drag, _draw, _send, shape_page
from twobyteasr.studio import shape_canvas_geometry as geo
from twobyteasr.studio.shape_canvas_tools import COLUMN_SLOT, HINT_SLOT, HINTS, NAMES
from twobyteasr.studio.shape_select_tool import SelectTool
from twobyteasr.timeline import content_shapes as cs

SHIFT = Qt.KeyboardModifier.ShiftModifier
ALT = Qt.KeyboardModifier.AltModifier
NONE = Qt.KeyboardModifier.NoModifier


def _settle(rounds=4):
    for _ in range(rounds):
        QApplication.processEvents()


def _source(card, index=None, source=0):
    items = card.stored_layer()['doc']['items']
    return items[card.item_index if index is None else index]['paths'][source]


def _scale(card):
    return card.editor._space().scale()


def _layer_of(card, point):
    return card.editor._space().layer(point.x(), point.y())


def _hover(page, point):
    _send(page.video_compositor, QEvent.Type.MouseMove, point, button=Qt.MouseButton.NoButton)


def _press_widget(widget, point):
    for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
        QApplication.sendEvent(widget, QMouseEvent(kind, QPointF(point), QPointF(widget.mapToGlobal(QPointF(point))),
                                                   Qt.MouseButton.LeftButton, held, NONE))


def _cell(widget, key):
    return next(rect for name, rect in widget.cells() if name == key).center()


def _shortcut(page, key, modifiers=NONE, text=''):
    """A key as Qt first offers it (ShortcutOverride): True when the picture took it."""
    event = QKeyEvent(QEvent.Type.ShortcutOverride, key, modifiers, text)
    event.ignore()
    QApplication.sendEvent(page.video_compositor, event)
    return event.isAccepted()


def _spot(card, layer_point):
    return _at(card, *layer_point)


# ---------------------------------------------------------------- the column and the tool model
def test_the_column_shows_for_a_paused_editable_shape_layer_and_its_clicks_pick_tools(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        scene, editor = page.video_compositor, card.editor
        tools = editor.tools
        told = []
        monkeypatch.setattr(card, 'tool_changed', lambda tool: told.append(tool), raising=False)
        mask = QPushButton()
        mask.setCheckable(True)
        page.object_mask_button = mask
        tools.follow()
        assert editor.tool == 'layer' and not editor.active and scene._crop_editing() is None
        assert tools.column.isVisible() and not tools.hint.isVisible(), 'the column shows in 图层 too; the hint does not'
        column = tools.column.geometry()
        assert column.left() < 40 and column.height() > 9*20 and scene.rect().contains(column)
        # A click on 选择 in the column: the editor takes the picture, the hint bar says what to do.
        _press_widget(tools.column, _cell(tools.column, 'select'))
        assert editor.tool == 'select' and editor.active and scene._crop_editing() is editor and told[-1] == 'select'
        assert tools.hint.isVisible() and tools.hint.text == HINTS['select_rect']
        assert QApplication.focusWidget() is scene
        _press_widget(tools.column, _cell(tools.column, 'pen'))
        assert editor.tool == 'pen' and told[-1] == 'pen'
        assert editor.set_tool('layer') and not editor.active and told[-1] == 'layer' and not tools.hint.isVisible()
        assert not editor.set_tool('nonsense')
        # Playing: nothing on the picture (and nothing looked at); paused again: back.
        assert editor.set_tool('select')
        page.video.playback_state_changed.emit(False)
        assert not tools.column.isVisible() and not tools.hint.isVisible() and not tools.timer.isActive()
        assert editor.tool == 'select', 'the tool stays for when the player stops'
        page.video.playback_state_changed.emit(True)
        assert tools.column.isVisible() and tools.hint.isVisible() and tools.timer.isActive()
        # Export borrows the canvas: no column.
        scene.set_interaction_enabled(False)
        tools.follow()
        assert not tools.column.isVisible()
        scene.set_interaction_enabled(True)
        track, clip = card.target()
        scene.set_selected_clip(clip.id)
        tools.follow()
        assert tools.column.isVisible()
        # The object mask tool turns on: back to 图层, the column goes (R1-8).
        mask.setChecked(True)
        tools.follow()
        assert editor.tool == 'layer' and not editor.active and not tools.column.isVisible()
        assert not editor.set_tool('select') and not editor.start() and mask.isChecked(), 'no tool takes the picture from it'
        mask.setChecked(False)
        tools.follow()
        assert tools.column.isVisible()
        # The 裁剪 card's editor takes the picture: the same, and it stays on.
        assert editor.set_tool('pen')
        crop = scene.crop_editor
        crop.active = True
        try:
            tools.follow()
            assert editor.tool == 'layer' and not tools.column.isVisible() and crop.active
            assert not editor.set_tool('pen') and crop.active and scene._crop_editing() is not editor
        finally:
            crop.active = False
        tools.follow()
        assert tools.column.isVisible()
        # A locked track: no column, and a tool cannot be picked.
        track, clip = card.target()
        track.locked = True
        page._refresh_video_transform_panel()
        tools.follow()
        assert not tools.column.isVisible() and not editor.set_tool('select')


def test_the_tool_keys_are_the_pictures_only_while_a_tool_is_on(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        editor = card.editor
        assert editor.tool == 'layer'
        assert not _shortcut(page, Qt.Key.Key_V), '图层: V keeps its old meaning'
        assert editor.tool == 'layer'
        assert editor.set_tool('select')
        for key, modifiers, text, tool in ((Qt.Key.Key_P, NONE, 'p', 'pen'), (Qt.Key.Key_Equal, NONE, '=', 'add'),
                                           (Qt.Key.Key_Minus, NONE, '-', 'delete'), (Qt.Key.Key_C, SHIFT, 'C', 'convert'),
                                           (Qt.Key.Key_M, NONE, 'm', 'rect'), (Qt.Key.Key_L, NONE, 'l', 'ellipse'),
                                           (Qt.Key.Key_L, SHIFT, 'L', 'star'), (Qt.Key.Key_Plus, SHIFT, '+', 'add'),
                                           (Qt.Key.Key_V, NONE, 'v', 'select')):
            assert _shortcut(page, key, modifiers, text) and editor.tool == tool, (key, modifiers, editor.tool)
        for key, modifiers in ((Qt.Key.Key_C, NONE), (Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier),
                               (Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier), (Qt.Key.Key_J, NONE)):
            assert not _shortcut(page, key, modifiers), 'not a tool key: the window keeps it'
        assert editor.tool == 'select'
        assert _shortcut(page, Qt.Key.Key_Escape) and editor.tool == 'layer', 'Esc in 选择: back to 图层'
        assert not _shortcut(page, Qt.Key.Key_M) and editor.tool == 'layer'


# ---------------------------------------------------------------- 选择: the handles
def test_rectangle_handles_resize_with_shift_and_alt_and_the_radius_dots_clamp(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        editor = card.editor
        assert editor.set_tool('select')
        first = _source(card)
        cx, cy, w, h = geo.box_of(first)
        scale = _scale(card)
        count = page.undo_stack.index()
        # The right side: the left side stays; previewed while dragged, one undo step when let go.
        grip = _spot(card, (cx+w/2, cy))
        scene = page.video_compositor
        _send(scene, QEvent.Type.MouseButtonPress, grip)
        for step in range(1, 5):
            _send(scene, QEvent.Type.MouseMove, grip+QPointF(10*step, 0))
        clip_id = card.target()[1].id
        assert clip_id in page._video_effects_preview_overrides and page.undo_stack.index() == count
        _send(scene, QEvent.Type.MouseButtonRelease, grip+QPointF(40, 0))
        source = _source(card)
        assert page.undo_stack.index() == count+1 and clip_id not in page._video_effects_preview_overrides
        assert source['w'] == pytest.approx(w+40/scale, abs=.05) and source['cx']-source['w']/2 == pytest.approx(cx-w/2, abs=.05)
        assert source['h'] == pytest.approx(h) and source['cy'] == pytest.approx(cy)
        # A corner with Shift keeps the proportions.
        cx, cy, w, h = geo.box_of(source)
        grip = _spot(card, (cx+w/2, cy+h/2))
        _drag(page, grip, grip+QPointF(30, 4), modifiers=SHIFT)
        source = _source(card)
        assert source['w']/source['h'] == pytest.approx(w/h, rel=1e-3) and source['w'] == pytest.approx(w+30/scale, abs=.1)
        assert source['cx']-source['w']/2 == pytest.approx(cx-w/2, abs=.05), 'the opposite corner stays'
        # Alt: about the middle.
        cx, cy, w, h = geo.box_of(source)
        grip = _spot(card, (cx, cy-h/2))
        _drag(page, grip, grip+QPointF(0, -20), modifiers=ALT)
        source = _source(card)
        assert source['cy'] == pytest.approx(cy, abs=.05) and source['h'] == pytest.approx(h+40/scale, abs=.1)
        # A still click on a handle writes nothing.
        count = page.undo_stack.index()
        _click(page, _spot(card, (source['cx']+source['w']/2, source['cy'])))
        assert page.undo_stack.index() == count and _source(card) == source
        # The radius dots: toward the middle is a bigger radius, at most half the short side.
        space = editor._space()
        dot = geo.radius_spot(source, (-1, -1), space)
        assert dot is not None and source['r'] == 0
        assert editor.select.hit(space, _spot(card, dot)) == ('radius', 0, -1, -1)
        start = _spot(card, dot)
        _drag(page, start, start+QPointF(9, 9))
        source = _source(card)
        assert source['r'] == pytest.approx(9/scale, abs=.05) and page.undo_stack.index() == count+1
        assert SelectTool.label_text(source) == f"{round(source['w'])} × {round(source['h'])} px · 圆角 {round(source['r'])}"
        start = _spot(card, geo.radius_spot(source, (1, 1), editor._space()))
        _drag(page, start, start+QPointF(-400, -400))
        source = _source(card)
        assert source['r'] == pytest.approx(min(source['w'], source['h'])/2, abs=1e-3), 'clamped to half the short side'
        # The hint follows the pointer.
        _hover(page, _spot(card, (source['cx']+source['w']/2, source['cy'])))
        assert editor.hint_key() == 'resize' and editor.tools.hint.text == HINTS['resize']
        _hover(page, _spot(card, (source['cx'], source['cy'])))
        assert editor.hint_key() == 'move'


def test_ellipse_and_star_handles(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        editor = card.editor
        width, height = card.stored_layer()['doc']['size']
        assert card.add_shape(dict(cs.ellipse_source(width, height), cx=120., cy=140.), '测试椭圆') == 1
        assert editor.set_tool('select')
        scale = _scale(card)
        source = _source(card)
        cx, cy, rx, ry = source['cx'], source['cy'], source['rx'], source['ry']
        grip = _spot(card, (cx+rx, cy))
        _drag(page, grip, grip+QPointF(20, 0))
        source = _source(card)
        assert source['rx'] == pytest.approx(rx+10/scale, abs=.05) and source['cx']-source['rx'] == pytest.approx(cx-rx, abs=.05)
        assert source['ry'] == pytest.approx(ry)
        cx, cy, rx, ry = source['cx'], source['cy'], source['rx'], source['ry']
        grip = _spot(card, (cx, cy+ry))
        _drag(page, grip, grip+QPointF(0, 16), modifiers=ALT)
        source = _source(card)
        assert source['ry'] == pytest.approx(ry+16/scale, abs=.05) and source['cy'] == pytest.approx(cy, abs=.05)
        cx, cy, rx, ry = source['cx'], source['cy'], source['rx'], source['ry']
        grip = _spot(card, (cx+rx, cy+ry))                                     # a corner of its box: both
        _drag(page, grip, grip+QPointF(12, 12), modifiers=SHIFT)
        source = _source(card)
        assert source['rx']/source['ry'] == pytest.approx(rx/ry, rel=1e-3) and source['rx'] > rx
        # A star: outer (Shift: the inner follows), inner, rotation (Shift: 15° steps).
        star = dict(cs.star_source(width, height), cx=330., cy=130., outer=50., inner=22.)
        assert card.add_shape(star, '测试星形') == 2
        assert editor.tool == 'select' and editor.kind == 'star'
        space = editor._space()
        spots = geo.star_spots(_source(card), space)
        grip = _spot(card, spots['outer'])                                      # straight up at rotation 0
        _drag(page, grip, grip+QPointF(0, -10*scale))
        source = _source(card)
        assert source['outer'] == pytest.approx(60, abs=.05) and source['inner'] == pytest.approx(22)
        grip = _spot(card, geo.star_spots(source, editor._space())['outer'])
        _drag(page, grip, grip+QPointF(0, 30*scale), modifiers=SHIFT)
        source = _source(card)
        assert source['outer'] == pytest.approx(30, abs=.05) and source['inner'] == pytest.approx(11, abs=.05)
        inner = geo.star_spots(source, editor._space())['inner']
        direction = (inner[0]-source['cx'], inner[1]-source['cy'])
        length = math.hypot(*direction)
        grip = _spot(card, inner)
        _drag(page, grip, grip+QPointF(direction[0]/length*4*scale, direction[1]/length*4*scale))
        source = _source(card)
        assert source['inner'] == pytest.approx(15, abs=.1) and source['outer'] == pytest.approx(30, abs=.05)
        rotate = geo.star_spots(source, editor._space())['rotate']
        reach = math.hypot(rotate[0]-source['cx'], rotate[1]-source['cy'])
        grip = _spot(card, rotate)
        target = _spot(card, (source['cx']+reach, source['cy']))                # a quarter turn clockwise
        _drag(page, grip, target, steps=8)
        source = _source(card)
        assert source['rotation'] == pytest.approx(90, abs=.5)
        rotate = geo.star_spots(source, editor._space())['rotate']
        angle = math.radians(90+37)                                             # 127° snaps to 120°
        target = _spot(card, (source['cx']+reach*math.cos(angle-math.pi/2), source['cy']+reach*math.sin(angle-math.pi/2)))
        _drag(page, _spot(card, rotate), target, steps=8, modifiers=SHIFT)
        source = _source(card)
        assert source['rotation'] == pytest.approx(120)
        assert SelectTool.label_text(source).startswith('外 30 · 内 15 px')


# ---------------------------------------------------------------- 选择: move and choose
def test_a_drag_inside_moves_a_shape_and_a_click_chooses_the_topmost(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        editor = card.editor
        rect = _source(card, 0)
        assert card.add_shape(dict(type='ellipse', cx=rect['cx']+rect['w']/2, cy=rect['cy'], rx=40., ry=40.), '盖在上面') == 1
        assert editor.set_tool('select') and card.item_index == 1
        scale = _scale(card)
        count = page.undo_stack.index()
        overlap = _spot(card, (rect['cx']+rect['w']/2-10, rect['cy']))
        rect_only = _spot(card, (rect['cx']-rect['w']/2+12, rect['cy']-rect['h']/2+30))
        _click(page, rect_only)
        assert card.item_index == 0 and page.undo_stack.index() == count, 'choosing is not an edit'
        _click(page, overlap)
        assert card.item_index == 1, 'the topmost shape under the pointer'
        _click(page, _spot(card, (5, 5)))                                       # empty picture: nothing happens
        assert card.item_index == 1 and page.undo_stack.index() == count
        # A press on another shape chooses it and the same drag moves it (one undo step).
        _drag(page, rect_only, rect_only+QPointF(24, -12))
        moved = _source(card, 0)
        assert card.item_index == 0 and page.undo_stack.index() == count+1
        assert moved['cx'] == pytest.approx(rect['cx']+24/scale, abs=.05) and moved['cy'] == pytest.approx(rect['cy']-12/scale, abs=.05)
        assert _source(card, 1)['cx'] == pytest.approx(rect['cx']+rect['w']/2), 'the other shape stays'
        page.undo_stack.undo()
        assert _source(card, 0) == rect
        # A pen path moves with all its vertices; with path keys, the move is a key at the playhead.
        assert editor.set_tool('pen')
        _draw(page, card, [(330., 200.), (420., 200.), (420., 250.)])
        assert editor.set_tool('select') and editor.kind == 'path'
        index = card.item_index
        card.path_key.click()
        before = _source(card)
        assert [row[0] for row in before.get('keys') or ()] == [0], 'a path key at 0 ms'
        page.timeline.set_playhead(2000)
        card.refresh()
        count = page.undo_stack.index()
        inside = _spot(card, (400., 225.))
        _drag(page, inside, inside+QPointF(-20, -10))
        after = _source(card)
        assert page.undo_stack.index() == count+1 and card.item_index == index
        assert [row[0] for row in after['keys']] == [0, 2000]
        key = after['keys'][1][1]['pts']
        assert key[0][:2] == pytest.approx([330-20/scale, 200-10/scale], abs=.05) and after['keys'][0][1] == before['keys'][0][1]
        # A double-click on the line takes the pen.
        line = _spot(card, (375., 200.-10/scale))
        _click(page, line)
        QApplication.sendEvent(page.video_compositor, QMouseEvent(QEvent.Type.MouseButtonDblClick, line,
                                                                  page.video_compositor.mapToGlobal(line),
                                                                  Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, NONE))
        _send(page.video_compositor, QEvent.Type.MouseButtonRelease, line)
        assert editor.tool == 'pen'


# ---------------------------------------------------------------- 矩形 / 椭圆 / 星形
def test_the_drawing_tools_draw_one_step_each_and_go_back_to_select(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='path') as (page, card):
        editor = card.editor
        scene = page.video_compositor
        assert editor.set_tool('rect')
        scale = _scale(card)
        start, end = _at(card, 100, 60), _at(card, 100, 60)+QPointF(60, 30)
        _send(scene, QEvent.Type.MouseButtonPress, start)
        for step in range(1, 5):
            _send(scene, QEvent.Type.MouseMove, start+(end-start)*(step/4))
        clip_id = card.target()[1].id
        shown = cs.layer_of(page._video_effects_preview_overrides[clip_id])['doc']['items']
        assert len(shown) == 1 and page.undo_stack.index() == 0, 'the new rectangle shows while it is dragged'
        _send(scene, QEvent.Type.MouseButtonRelease, end)
        items = card.stored_layer()['doc']['items']
        source = items[-1]['paths'][0]
        assert page.undo_stack.index() == 1 and len(items) == 1 and source['type'] == 'rect'
        assert source['w'] == pytest.approx(60/scale, abs=.05) and source['h'] == pytest.approx(30/scale, abs=.05)
        assert (source['cx'], source['cy']) == pytest.approx(_layer_of(card, (start+end)/2), abs=.05)
        assert editor.tool == 'select' and card.item_index == 0 and editor.kind == 'rect'
        # Shift: a square; Alt: from the middle.
        assert editor.set_tool('rect')
        start = _at(card, 300, 200)
        _drag(page, start, start+QPointF(50, 20), modifiers=SHIFT)
        source = card.stored_layer()['doc']['items'][-1]['paths'][0]
        assert source['w'] == pytest.approx(source['h']) == pytest.approx(50/scale, abs=.05)
        assert editor.set_tool('ellipse')
        start = _at(card, 240, 135)
        _drag(page, start, start+QPointF(30, 12), modifiers=ALT)
        source = card.stored_layer()['doc']['items'][-1]['paths'][0]
        assert source['type'] == 'ellipse' and (source['cx'], source['cy']) == pytest.approx((240, 135), abs=.05)
        assert source['rx'] == pytest.approx(30/scale, abs=.05) and source['ry'] == pytest.approx(12/scale, abs=.05)
        assert editor.set_tool('ellipse')
        _drag(page, _at(card, 50, 200), _at(card, 50, 200)+QPointF(40, 16), modifiers=SHIFT)
        source = card.stored_layer()['doc']['items'][-1]['paths'][0]
        assert source['rx'] == pytest.approx(source['ry']) == pytest.approx(20/scale, abs=.05)
        assert editor.set_tool('star')
        start = _at(card, 400, 80)
        _drag(page, start, start+QPointF(30, 40), modifiers=ALT)
        source = card.stored_layer()['doc']['items'][-1]['paths'][0]
        assert source['type'] == 'star' and (source['cx'], source['cy']) == pytest.approx((400, 80), abs=.05)
        assert source['outer'] == pytest.approx(50/scale, abs=.05) and source['inner'] == pytest.approx(source['outer']*.45, abs=.01)
        # A click without a drag: the default size where it was clicked.
        count = page.undo_stack.index()
        assert editor.set_tool('rect')
        _click(page, _at(card, 150, 220))
        items = card.stored_layer()['doc']['items']
        source = items[-1]['paths'][0]
        width, height = card.stored_layer()['doc']['size']
        default = cs.rect_source(width, height)
        assert page.undo_stack.index() == count+1 and (source['cx'], source['cy']) == pytest.approx((150, 220), abs=.05)
        assert (source['w'], source['h']) == pytest.approx((default['w'], default['h']))
        assert card.item_index == len(items)-1 and editor.tool == 'select'


# ---------------------------------------------------------------- the pen's badges and the point tools
def test_pen_cursor_badges_and_the_point_tools(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch) as (page, card):
        editor = card.editor
        assert editor.set_tool('pen')
        _draw(page, card, SQUARE)
        path = _source(card)
        middle = _at(card, 230, 60)                                             # on the top line
        _hover(page, middle)
        assert editor.cursor_badge == 'add' and editor.hint_key() == 'add_here'
        _hover(page, _at(card, 30, 250))
        assert editor.cursor_badge == '' and editor.hint_key() == 'edit'
        _hover(page, _at(card, *SQUARE[1]))
        assert editor.cursor_badge is None, 'a vertex: the grab hand'
        # While drawing: the first vertex says it closes.
        _click(page, _at(card, 40, 240))
        _click(page, _at(card, 90, 250))
        _hover(page, _at(card, 40, 240))
        assert editor.drawing and editor.cursor_badge == 'close' and editor.hint_key() == 'close'
        assert editor.finish_drawing() and not editor.drawing
        card.choose_item(0)
        # 删点: a click on a vertex removes it (one undo step).
        assert editor.set_tool('delete')
        _hover(page, _at(card, *SQUARE[3]))
        assert editor.cursor_badge == 'delete'
        _hover(page, middle)
        assert editor.cursor_badge == '', '删点 does nothing on a line'
        count = page.undo_stack.index()
        _click(page, middle)
        assert page.undo_stack.index() == count and len(_source(card)['pts']) == 4
        _click(page, _at(card, *SQUARE[3]))
        assert page.undo_stack.index() == count+1 and len(_source(card)['pts']) == 3
        page.undo_stack.undo()
        assert _source(card) == path
        # 加点: only on a line.
        assert editor.set_tool('add')
        _hover(page, middle)
        assert editor.cursor_badge == 'add'
        _click(page, _at(card, *SQUARE[1]))
        assert len(_source(card)['pts']) == 4, '加点 does nothing on a vertex'
        _click(page, middle)
        assert len(_source(card)['pts']) == 5
        page.undo_stack.undo()
        # 转换点: a click toggles, a drag from a corner pulls out mirrored handles.
        assert editor.set_tool('convert')
        _hover(page, _at(card, *SQUARE[2]))
        assert editor.cursor_badge == 'convert'
        count = page.undo_stack.index()
        _click(page, _at(card, *SQUARE[2]))
        row = _source(card)['pts'][2]
        assert page.undo_stack.index() == count+1 and not geo.corner(row)
        _click(page, _at(card, *SQUARE[2]))
        assert geo.corner(_source(card)['pts'][2])
        start = _at(card, *SQUARE[0])
        _drag(page, start, start+QPointF(30, -10))
        row = _source(card)['pts'][0]
        assert row[4:6] == pytest.approx(_layer_of(card, start+QPointF(30, -10)), abs=1e-3)
        assert row[2:4] == pytest.approx((2*row[0]-row[4], 2*row[1]-row[5]), abs=1e-3)
        assert row[:2] == pytest.approx(list(SQUARE[0]), abs=1e-3)
        # A rectangle has no points: the hint says so.
        width, height = card.stored_layer()['doc']['size']
        card.add_shape(cs.rect_source(width, height), '测试矩形')
        assert editor.tool == 'convert' and editor.hint_key() == 'no_points'


# ---------------------------------------------------------------- the hint bar
def test_the_hint_bar_takes_back_cancels_and_finishes_a_path_being_drawn(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch) as (page, card):
        editor, tools = card.editor, card.editor.tools
        assert editor.set_tool('pen')
        assert tools.hint.isVisible() and not tools.hint.buttons and tools.hint.text == HINTS['empty']
        for point in SQUARE[:3]:
            _click(page, _at(card, *point))
        assert editor.drawing and tools.hint.buttons and [key for key, _rect in tools.hint.cells()] == ['back', 'cancel', 'done']
        assert tools.hint.text == HINTS['draw']
        _press_widget(tools.hint, _cell(tools.hint, 'back'))                    # 撤一个点
        assert editor.drawing and len(_source(card)['pts']) == 2
        _press_widget(tools.hint, _cell(tools.hint, 'done'))                    # 完成: open
        path = _source(card)
        assert not editor.drawing and not path['closed'] and len(path['pts']) == 2 and not tools.hint.buttons
        # 取消: the path being drawn goes as one undo step (its own shape with it), a draft just goes.
        count = page.undo_stack.index()
        triangle = [(300., 150.), (360., 150.), (330., 200.)]
        for point in triangle:
            _click(page, _at(card, *point))
        assert len(card.item()['paths']) == 2 and page.undo_stack.index() == count+2
        _press_widget(tools.hint, _cell(tools.hint, 'cancel'))
        assert not editor.drawing and len(card.item()['paths']) == 1 and page.undo_stack.index() == count+3
        _click(page, _at(card, 300, 240))
        assert editor.drawing and editor.local
        _press_widget(tools.hint, _cell(tools.hint, 'cancel'))
        assert not editor.drawing and not editor.local and page.undo_stack.index() == count+3
        # The bar follows the tool.
        assert editor.set_tool('select')
        assert tools.hint.text == HINTS['select_path'] and tools.hint.title == '选择'


def test_the_pieces_publish_their_own_pictures_into_their_slots(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        editor, tools = card.editor, card.editor.tools
        published, removed = [], []

        def publish(slot, image, rect, **options):        # the picture's own slots (0, 3, ...) are not looked at
            if slot in (COLUMN_SLOT, HINT_SLOT):
                published.append((slot, image.copy(), rect, options.get('context', {}).get('caller')))
            return True
        monkeypatch.setattr(page.video, 'publish_compositor_overlay', publish)
        monkeypatch.setattr(page.video, 'remove_compositor_overlay', lambda slot, **_options: removed.append(slot) or True)
        assert editor.set_tool('select')
        _settle()
        tools.column.show_look(force=True)
        tools.hint.show_look(force=True)
        slots = {entry[0] for entry in published}
        assert {COLUMN_SLOT, HINT_SLOT} <= slots and all(entry[3] == 'ShapeCanvasTools' for entry in published)
        column = next(entry for entry in reversed(published) if entry[0] == COLUMN_SLOT)
        scene = page.video_compositor
        assert column[2].topLeft() == tools.column.mapTo(page.video, tools.column.rect().topLeft())
        image = column[1]
        assert image.width() >= tools.column.width() and image.pixelColor(image.width()//2, 4).alpha() > 0
        # The chosen cell is lit: its middle differs from an unchosen one's.
        ratio = image.devicePixelRatio()
        chosen = _cell(tools.column, 'select')
        other = _cell(tools.column, 'star')
        lit = image.pixelColor(round((chosen.x()-10)*ratio), round(chosen.y()*ratio))
        dull = image.pixelColor(round((other.x()-10)*ratio), round(other.y()*ratio))
        assert lit != dull
        # Only a changed look goes out again.
        count = len(published)
        tools.column.show_look()
        tools.refresh()
        assert len(published) == count
        assert editor.set_tool('pen')
        assert len(published) > count
        # Going away takes the pictures off the player.
        assert editor.set_tool('layer')
        assert HINT_SLOT in removed
        page.video.playback_state_changed.emit(False)
        assert COLUMN_SLOT in removed and not scene.isHidden()
        assert NAMES[0] == 'layer'


def test_one_select_handle_drag_step_is_quick(tmp_path, monkeypatch):
    """R1-9: about 10 ms or less per step of a handle drag on the GUI thread, the compositor's own redraw left
    out (it is stubbed): the rectangle's size handle, then a 200-vertex pen shape moved."""
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        editor = card.editor
        rows = []
        for index in range(200):
            angle = 2*math.pi*index/200
            x, y = 240+110*math.cos(angle), 135+110*math.sin(angle)
            rows.append([x, y, x, y, x, y])
        assert editor.set_tool('select')
        scene = page.video_compositor
        monkeypatch.setattr(page, '_sync_video_compositor', lambda *_args, **_kwargs: None)
        monkeypatch.setattr(scene, '_redraw_now', lambda: None)
        source = _source(card)
        grip = _spot(card, (source['cx']+source['w']/2, source['cy']+source['h']/2))
        took = []
        _send(scene, QEvent.Type.MouseButtonPress, grip)
        for step in range(1, 41):
            point = grip+QPointF(3+step*.7, step*.5)
            began = time.perf_counter()
            _send(scene, QEvent.Type.MouseMove, point)
            took.append((time.perf_counter()-began)*1000)
        _send(scene, QEvent.Type.MouseButtonRelease, point)
        median = statistics.median(took)
        print(f'rectangle handle drag step: median {median:.2f} ms, max {max(took):.2f} ms')
        assert median <= 10, took
        assert page.undo_stack.index() == 1
        assert card.add_path(dict(closed=True, pts=rows), '测试路径') == 0
        card.refresh()
        assert editor.kind == 'path'
        inside = _spot(card, (240, 135))
        took = []
        _send(scene, QEvent.Type.MouseButtonPress, inside)
        for step in range(1, 41):
            point = inside+QPointF(3+step*.7, step*.5)
            began = time.perf_counter()
            _send(scene, QEvent.Type.MouseMove, point)
            took.append((time.perf_counter()-began)*1000)
        _send(scene, QEvent.Type.MouseButtonRelease, point)
        median = statistics.median(took)
        print(f'200-vertex shape move step: median {median:.2f} ms, max {max(took):.2f} ms')
        assert median <= 10, took


def test_the_pen_coach_ticks_its_steps_counts_three_paths_and_can_be_turned_off(tmp_path, monkeypatch):
    from tests.test_shape_pen_editor import _key
    from twobyteasr.studio import shape_canvas_tools as module
    store = module._coach_store()
    for key in ('studio/shape_pen_coach_uses', 'studio/shape_pen_coach_off'):
        store.remove(key)
    module._COACH.clear()
    with shape_page(tmp_path, monkeypatch) as (page, card):
        editor, tools = card.editor, card.editor.tools
        coach = tools.coach
        published = []
        monkeypatch.setattr(page.video, 'publish_compositor_overlay',
                            lambda slot, image, rect, **options: published.append(slot) or True, raising=False)
        assert not coach.isVisible()
        assert editor.set_tool('pen')
        _settle()
        assert coach.isVisible() and coach.done == (False, False) and coach.now() == 0 and coach.uses == 0
        assert module.COACH_SLOT in published, 'its own overlay slot, as the column and the hint bar'
        off = next(rect for key, rect in coach.cells() if key == 'off').toAlignedRect()
        assert coach.mask().boundingRect() == off, 'only 不再提示 takes the mouse: pen clicks go through'
        assert coach.geometry().left() >= tools.column.geometry().right(), 'beside the tool column, not over it'
        _click(page, _at(card, 120., 60.))
        assert coach.done == (True, False) and coach.now() == 1
        _drag(page, _at(card, 340., 60.), _at(card, 380., 110.))              # a pulled vertex: a curve
        assert coach.done == (True, True) and coach.now() == 2
        _click(page, _at(card, 340., 210.))
        _key(page, Qt.Key.Key_Return)
        _settle()
        assert not editor.drawing and module.coach_state()[0] == 1 and not coach.isVisible()
        module._COACH.clear()
        assert module.coach_state() == (1, False), 'kept in the settings'
        # The next two new paths show it again (第 2 / 3 次), then no more.
        for uses, first, second in ((1, (150., 230.), (250., 240.)), (2, (200., 150.), (260., 160.))):
            _click(page, _at(card, *first))
            _settle()
            assert coach.isVisible() and coach.uses == uses
            _click(page, _at(card, *second))
            _key(page, Qt.Key.Key_Return)
            _settle()
        assert module.coach_state()[0] == 3
        _click(page, _at(card, 420., 250.))
        _settle()
        assert editor.drawing and not coach.isVisible()
        _key(page, Qt.Key.Key_Escape)
        # 不再提示
        store.remove('studio/shape_pen_coach_uses')
        module._COACH.clear()
        assert editor.set_tool('select') and editor.set_tool('pen')
        _click(page, _at(card, 170., 40.))
        _settle()
        assert coach.isVisible()
        _press_widget(coach, coach.cells()[0][1].center())
        assert not coach.isVisible() and module.coach_state()[1]
        module._COACH.clear()
        assert module.coach_state()[1], '不再提示 is kept'
        assert editor.drawing, 'the click on 不再提示 left the path being drawn alone'
