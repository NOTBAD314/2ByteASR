"""2026-12-10 (motion workbench M1-3): the 形状 card's 钢笔 on the picture.

A real Studio page with a shape layer, driven with synthetic mouse and key events on the compositor:
corner clicks and closing on the first vertex, pulled smooth vertices with symmetric handles, a smooth
pair kept in line and Alt breaking it, Alt-click / double-click for corner ⇄ smooth, a vertex added on
a line without changing the outline (in every path key too), Backspace / Delete, 设为第一个点, several
subpaths and parametric outlines, a reach in screen pixels at two preview sizes, one undo step per
drag, path keys at two playheads, and the time one handle-drag step takes on a 200-vertex path.
"""
import math
import statistics
import time
from contextlib import contextmanager

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QImage, QKeyEvent, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication

from tests.layer_parity import SIZE
from twobyteasr.studio.crop_shape_editor import GRAB, LINE_GRAB
from twobyteasr.studio.shape_pen_editor import HINTS, smoothed
from twobyteasr.timeline import content_shapes as cs
from tests.studio_layers import planted

ALT = Qt.KeyboardModifier.AltModifier
SQUARE = [(120., 60.), (340., 60.), (340., 210.), (120., 210.)]


# ---------------------------------------------------------------- the page
def _card(page):
    card = getattr(page, 'shape_card', None)
    if card is None:                # until studio_workspace builds the card next to the other clip cards
        from twobyteasr.studio.shape_card import ShapeCard
        card = page.shape_card = ShapeCard(page, page.video_motion_card.parentWidget().layout())
        summaries = page._refresh_video_summaries

        def refreshed():
            summaries()
            card.refresh()
        page._refresh_video_summaries = refreshed
    return card


@contextmanager
def shape_page(tmp_path, monkeypatch, shape='path'):
    """A Studio page with a 480 × 270 shape layer above the film, selected, its card built."""
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    from tests.studio_layers import select, studio
    with studio(tmp_path, monkeypatch) as page:
        before = {clip.id for track in page.project.video_tracks for clip in track.clips}
        page.undo_stack.push(CreateGeneratorCommand(page.project, GeneratorSpec('shape', shape=shape, width=SIZE[0], height=SIZE[1],
                                                                                duration_ms=4000), 0, ''))
        track, clip = next((track, clip) for track in page.project.video_tracks for clip in track.clips
                           if clip.id not in before)
        select(page, track, clip)
        card = _card(page)
        card.refresh()
        page.undo_stack.clear()
        yield page, card


def _send(scene, kind, point, button=Qt.MouseButton.LeftButton, modifiers=Qt.KeyboardModifier.NoModifier):
    held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else button
    pressed = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else button
    QApplication.sendEvent(scene, QMouseEvent(kind, QPointF(point), QPointF(scene.mapToGlobal(QPointF(point))),
                                              pressed, held, modifiers))


def _at(card, x, y):
    """Layer pixels to the compositor's widget pixels."""
    return QPointF(*card.editor._space().screen(x, y))


def _layer(card, point):
    return card.editor._space().layer(point.x(), point.y())


def _click(page, point, **options):
    scene = page.video_compositor
    _send(scene, QEvent.Type.MouseButtonPress, point, **options)
    _send(scene, QEvent.Type.MouseButtonRelease, point, **options)


def _drag(page, start, end, steps=4, **options):
    scene = page.video_compositor
    _send(scene, QEvent.Type.MouseButtonPress, start, **options)
    for step in range(1, steps+1):
        _send(scene, QEvent.Type.MouseMove, start+(end-start)*(step/steps), **options)
    _send(scene, QEvent.Type.MouseButtonRelease, end, **options)


def _double(page, point):
    scene = page.video_compositor
    _click(page, point)
    QApplication.sendEvent(scene, QMouseEvent(QEvent.Type.MouseButtonDblClick, point, scene.mapToGlobal(point),
                                              Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                              Qt.KeyboardModifier.NoModifier))
    _send(scene, QEvent.Type.MouseButtonRelease, point)


def _key(page, key):
    QApplication.sendEvent(page.video_compositor, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))


def _items(card):
    return card.stored_layer()['doc']['items']


def _source(card, index=0):
    return card.item(card.stored_layer())['paths'][index]


def _draw(page, card, points, close=True):
    for point in points:
        _click(page, _at(card, *point))
    if close:
        _click(page, _at(card, *points[0]))
    else:
        _key(page, Qt.Key.Key_Return)


# ---------------------------------------------------------------- outlines
def _outline(path, per_segment):
    rows = []
    for index in range(cs.segment_count(path)):
        curve = cs._segment(path['pts'], index, path['closed'])
        rows.extend(cs.cubic_point(curve, step/per_segment) for step in range(per_segment+1))
    return np.array(rows)


def _gap(new, old):
    """The largest distance from a point of ``new``'s outline to ``old``'s, both sampled densely, either way."""
    def one_way(a, b):
        points, line = _outline(a, 120), _outline(b, 2000)
        start, step = line[:-1], line[1:]-line[:-1]
        reach = (step**2).sum(axis=1)
        worst = 0.
        for chunk in np.array_split(points, max(1, len(points)//40)):
            offset = chunk[:, None, :]-start[None, :, :]
            t = np.clip((offset*step[None]).sum(axis=2)/np.maximum(reach, 1e-12)[None], 0, 1)
            nearest = np.sqrt(((offset-t[..., None]*step[None])**2).sum(axis=2)).min(axis=1)
            worst = max(worst, float(nearest.max()))
        return worst
    return max(one_way(new, old), one_way(old, new))


def _corner(row):
    return row[2:4] == row[:2] and row[4:6] == row[:2]


# ---------------------------------------------------------------- drawing
def test_corner_clicks_draw_a_path_and_the_first_vertex_closes_it(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch) as (page, card):
        scene = page.video_compositor
        editor = card.editor
        assert editor.set_tool('pen')                             # the tool column's 钢笔 (the card has no tool row)
        assert editor.active and editor.tool == 'pen' and scene._crop_editing() is editor
        assert scene.window().focusWidget() is scene, 'Esc works without a click first'
        assert editor.hint() == HINTS['empty']
        _click(page, _at(card, *SQUARE[0]))
        assert editor.drawing and len(editor.local) == 1 and page.undo_stack.count() == 0 and not _items(card)
        assert editor.hint() == HINTS['draw']
        for count, corner in enumerate(SQUARE[1:], 2):
            _click(page, _at(card, *corner))
            path = _source(card)
            assert len(path['pts']) == count and not path['closed'] and page.undo_stack.count() == count-1
        item = card.item()
        assert item['stroke']['on'] and not item['fill']['on'], 'an open path is stroked'
        _click(page, _at(card, *SQUARE[0]))                       # the first vertex closes it
        path = _source(card)
        assert path['closed'] and len(path['pts']) == 4 and all(_corner(row) for row in path['pts'])
        assert np.array([row[:2] for row in path['pts']]) == pytest.approx(np.array(SQUARE), abs=1e-3)
        assert page.undo_stack.count() == 4, 'at most one undo step per vertex'
        item = card.item()
        assert item['fill']['on'] and not item['stroke']['on'], 'closed, its own shape is filled as add_path fills one'
        assert not editor.drawing and editor.active and editor.hint() == HINTS['edit']
        assert card.closed.isChecked()
        # Painted over the picture: the path and its vertices (the hint is a widget of its own now).
        local, matrix = scene.crop_space()
        image = QImage(scene.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        editor.paint(painter, local, matrix)
        painter.end()
        corner = _at(card, *SQUARE[2])
        assert image.pixelColor(int(corner.x()), int(corner.y())).alpha() > 0
        middle = _at(card, 230, 135)
        assert image.pixelColor(int(middle.x()), int(middle.y())).alpha() == 0, 'only overlay graphics'
        # Esc goes back to 选择, and from 选择 to 图层 (the transform box).
        _key(page, Qt.Key.Key_Escape)
        assert editor.active and editor.tool == 'select' and scene._crop_editing() is editor
        _key(page, Qt.Key.Key_Escape)
        assert not editor.active and editor.tool == 'layer' and scene._crop_editing() is None


def test_a_drag_pulls_symmetric_handles_and_alt_breaks_a_pair(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch) as (page, card):
        editor = card.editor
        assert editor.start()
        _click(page, _at(card, 80, 200))
        start = _at(card, 240, 80)
        _drag(page, start, start+QPointF(40, -20))                # press and drag: a smooth vertex
        assert page.undo_stack.count() == 1
        _click(page, _at(card, 400, 200))
        _key(page, Qt.Key.Key_Return)                             # Enter leaves it open
        path = _source(card)
        assert not editor.drawing and not path['closed'] and len(path['pts']) == 3 and page.undo_stack.count() == 2
        x, y, in_x, in_y, out_x, out_y = path['pts'][1]
        assert (out_x, out_y) == pytest.approx(_layer(card, start+QPointF(40, -20)), abs=1e-3)
        assert (in_x, in_y) == pytest.approx((2*x-out_x, 2*y-out_y), abs=1e-3), 'the incoming handle mirrors it'
        # Choose the vertex (a click writes nothing), then drag its outgoing handle: the pair stays one line.
        _click(page, _at(card, x, y))
        assert editor.selected_vertex() == (0, 1) and page.undo_stack.count() == 2
        before = _source(card)['pts'][1]
        grip = _at(card, out_x, out_y)
        _drag(page, grip, grip+QPointF(10, 25))
        row = _source(card)['pts'][1]
        assert page.undo_stack.count() == 3 and row[:2] == pytest.approx(before[:2])
        assert row[4:6] == pytest.approx(_layer(card, grip+QPointF(10, 25)), abs=1e-3)
        a = np.subtract(row[2:4], row[:2])
        b = np.subtract(row[4:6], row[:2])
        assert abs(a[0]*b[1]-a[1]*b[0]) < 1e-3*np.linalg.norm(a)*np.linalg.norm(b) and a @ b < 0, 'collinear'
        assert np.linalg.norm(a) == pytest.approx(math.dist(before[2:4], before[:2]), abs=1e-3), 'its own length'
        # Alt: only the dragged handle moves; afterwards a plain drag keeps the pair broken.
        grip = _at(card, *row[2:4])
        _drag(page, grip, grip+QPointF(-15, 30), modifiers=ALT)
        broken = _source(card)['pts'][1]
        assert page.undo_stack.count() == 4 and broken[4:6] == pytest.approx(row[4:6], abs=1e-4)
        assert broken[2:4] == pytest.approx(_layer(card, grip+QPointF(-15, 30)), abs=1e-3)
        grip = _at(card, *broken[4:6])
        _drag(page, grip, grip+QPointF(12, 0))
        again = _source(card)['pts'][1]
        assert page.undo_stack.count() == 5 and again[2:4] == pytest.approx(broken[2:4], abs=1e-4)
        # Shift keeps a handle on a 45° line through its vertex (on the screen).
        grip = _at(card, *again[4:6])
        _drag(page, grip, grip+QPointF(37, 31), modifiers=Qt.KeyboardModifier.ShiftModifier)
        snapped = _source(card)['pts'][1]
        dx, dy = (_at(card, *snapped[4:6])-_at(card, *snapped[:2])).toTuple()
        assert math.degrees(math.atan2(dy, dx)) % 45 == pytest.approx(0, abs=.05) or \
            math.degrees(math.atan2(dy, dx)) % 45 == pytest.approx(45, abs=.05)


def test_alt_click_and_double_click_switch_corner_and_smooth_and_a_line_takes_a_vertex(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch) as (page, card):
        editor = card.editor
        assert editor.start()
        _draw(page, card, SQUARE)
        count = page.undo_stack.count()
        _click(page, _at(card, *SQUARE[1]), modifiers=ALT)          # corner → smooth
        path = _source(card)
        expected = smoothed(dict(closed=True, pts=[[*point]*3 for point in SQUARE]), 1)
        assert path['pts'][1] == pytest.approx(expected, abs=1e-3) and page.undo_stack.count() == count+1
        p0, p1, p2 = (np.array(point) for point in SQUARE[:3])
        direction = (p2-p0)/np.linalg.norm(p2-p0)
        assert path['pts'][1][2:4] == pytest.approx(p1-direction*np.linalg.norm(p1-p0)/3, abs=1e-3)
        assert path['pts'][1][4:6] == pytest.approx(p1+direction*np.linalg.norm(p2-p1)/3, abs=1e-3)
        _click(page, _at(card, *SQUARE[1]), modifiers=ALT)          # smooth → corner
        assert _corner(_source(card)['pts'][1]) and page.undo_stack.count() == count+2
        _double(page, _at(card, *SQUARE[2]))                        # a double-click: smooth again
        assert not _corner(_source(card)['pts'][2]) and page.undo_stack.count() == count+3
        # A click on a line (a few screen pixels off it) adds a vertex there; the outline stays.
        before = _source(card)
        curve = cs._segment(before['pts'], 1, True)
        spot = _at(card, *cs.cubic_point(curve, .37))+QPointF(2, 2)
        count = page.undo_stack.count()
        _click(page, spot)
        after = _source(card)
        assert len(after['pts']) == 5 and page.undo_stack.count() == count+1 and editor.selected_vertex() == (0, 2)
        assert _gap(after, before) < .05
        added = _at(card, *after['pts'][2][:2])
        assert max(abs(added.x()-spot.x()), abs(added.y()-spot.y())) < 3
        # A double-click on a line adds one vertex, not a changed one.
        curve = cs._segment(after['pts'], 3, True)
        _double(page, _at(card, *cs.cubic_point(curve, .5)))
        assert len(_source(card)['pts']) == 6 and _gap(_source(card), before) < .05


def test_backspace_takes_back_while_drawing_and_delete_removes_the_chosen_vertex(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch) as (page, card):
        editor = card.editor
        assert editor.start()
        for point in SQUARE[:3]:
            _click(page, _at(card, *point))
        assert len(_source(card)['pts']) == 3 and page.undo_stack.count() == 2
        _key(page, Qt.Key.Key_Backspace)
        assert len(_source(card)['pts']) == 2 and editor.drawing and page.undo_stack.count() == 3
        _key(page, Qt.Key.Key_Backspace)                          # back to a lone vertex: the path and its shape go
        assert not _items(card) and editor.drawing and len(editor.local) == 1 and page.undo_stack.count() == 4
        _key(page, Qt.Key.Key_Backspace)
        assert not editor.drawing and not editor.local and page.undo_stack.count() == 4
        _draw(page, card, SQUARE[:3], close=False)
        assert len(_items(card)) == 1 and len(_source(card)['pts']) == 3
        _click(page, _at(card, *SQUARE[1]))
        _key(page, Qt.Key.Key_Delete)
        path = _source(card)
        assert np.array([row[:2] for row in path['pts']]) == pytest.approx(np.array([SQUARE[0], SQUARE[2]]), abs=1e-3)
        assert editor.selected_vertex() is None
        # A draft of one vertex: Esc drops it and goes back to 选择.
        _click(page, _at(card, 60, 240))
        assert editor.drawing and editor.local
        _key(page, Qt.Key.Key_Escape)
        assert editor.tool == 'select' and not editor.drawing and not editor.local
        assert len(_items(card)) == 1 and len(_source(card)['pts']) == 2


def test_first_vertex_subpaths_and_parametric_outlines(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch) as (page, card):
        editor = card.editor
        assert editor.start()
        _draw(page, card, SQUARE)
        _click(page, _at(card, *SQUARE[2]))
        assert editor.selected_vertex() == (0, 2) and card.first_button.isEnabled()
        card._set_first()
        path = _source(card)
        assert path['pts'][0][:2] == pytest.approx(list(SQUARE[2])) and len(path['pts']) == 4
        assert editor.selected_vertex() == (0, 0)
        # A second path in the same shape (a pen shape is chosen): its own subpath, the shape's fill kept.
        triangle = [(200., 100.), (260., 100.), (230., 160.)]
        _draw(page, card, triangle)
        item = card.item()
        assert len(_items(card)) == 1 and len(item['paths']) == 2 and editor.source_index() == 1
        assert item['fill']['on'] and not item['stroke']['on']
        _click(page, _at(card, *SQUARE[1]))                       # a vertex of the other path picks it
        assert editor.source_index() == 0 and editor.selected_vertex()[0] == 0
        # A rectangle: drawn as a thin outline, not the pen's to change; a click on it starts a new path.
        card.add_item('rect')
        assert card.item()['paths'][0]['type'] == 'rect' and not editor.pens and len(editor.outlines) == 1
        rect = cs.source_to_path(card.item()['paths'][0])
        count = page.undo_stack.count()
        _click(page, _at(card, *rect['pts'][0][:2]))
        assert editor.drawing and len(editor.local) == 1 and page.undo_stack.count() == count
        _click(page, _at(card, 30, 30))
        _key(page, Qt.Key.Key_Return)
        assert len(_items(card)) == 3 and card.item()['paths'][0]['type'] == 'path', 'a new pen shape'


def test_the_reach_is_in_screen_pixels_at_any_preview_size(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch) as (page, card):
        editor = card.editor
        assert editor.start()
        _draw(page, card, SQUARE)
        scales = []
        for size in ((1520, 900), (1000, 640)):
            page.resize(*size)
            for _ in range(10):
                QApplication.processEvents()
            space = editor._space()
            scales.append(space.m[0])
            corner = _at(card, *SQUARE[1])                        # top right: outward is up and right
            _click(page, corner+QPointF(GRAB-1, -(GRAB-1)))
            assert editor.selected_vertex() == (0, 1) and not editor.drawing
            _click(page, corner+QPointF(GRAB+2, -(GRAB+2)))       # too far: a new path starts there
            assert editor.drawing
            _key(page, Qt.Key.Key_Backspace)
            assert not editor.drawing
            middle = _at(card, 230, 60)                           # the top line
            assert editor._hit(space, middle.x(), middle.y()-(LINE_GRAB-1))[0] == 'line'
            assert editor._hit(space, middle.x(), middle.y()-(LINE_GRAB+2)) is None
        assert scales[0]/scales[1] > 1.4, scales


def test_one_drag_is_one_undo_step_and_undo_brings_the_path_back(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch) as (page, card):
        editor = card.editor
        assert editor.start()
        _draw(page, card, SQUARE)
        clip_id = page._selected_video_clip()[1].id
        before = _source(card)
        count = page.undo_stack.count()
        scene = page.video_compositor
        start = _at(card, *SQUARE[2])
        _send(scene, QEvent.Type.MouseButtonPress, start)
        for step in range(1, 6):
            _send(scene, QEvent.Type.MouseMove, start+QPointF(6*step, 4*step))
        shown = cs.layer_of(page._video_effects_preview_overrides[clip_id])['doc']['items'][0]['paths'][0]
        assert shown['pts'][2][:2] != pytest.approx(before['pts'][2][:2]) and _source(card) == before
        assert page.undo_stack.count() == count, 'a drag previews without an undo step'
        _send(scene, QEvent.Type.MouseButtonRelease, start+QPointF(30, 20))
        moved = _source(card)
        assert page.undo_stack.count() == count+1 and clip_id not in page._video_effects_preview_overrides
        assert moved['pts'][2][:2] == pytest.approx(_layer(card, start+QPointF(30, 20)), abs=1e-3)
        assert moved['pts'][2][2:] == pytest.approx(moved['pts'][2][:2]*2, abs=1e-3), 'its handles came along'
        page.undo_stack.undo()
        assert _source(card) == before and editor.pens[0]['pts'] == before['pts']
        page.undo_stack.redo()
        assert _source(card) == moved
        # A click, and a drag that comes back to where it started, write nothing.
        count = page.undo_stack.count()
        spot = _at(card, *moved['pts'][2][:2])
        _click(page, spot)
        _send(scene, QEvent.Type.MouseButtonPress, spot)
        _send(scene, QEvent.Type.MouseMove, spot+QPointF(20, 0))
        _send(scene, QEvent.Type.MouseMove, spot)
        _send(scene, QEvent.Type.MouseButtonRelease, spot)
        assert page.undo_stack.count() == count and _source(card) == moved
        # The shown clip changes or its track is locked: the tool goes off.
        page.project.video_tracks[1].locked = True
        page._refresh_video_transform_panel()
        assert not editor.active
        planted(page)


def test_path_keys_at_two_playheads_morph_between_them(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch) as (page, card):
        editor = card.editor
        assert editor.start()
        _draw(page, card, SQUARE)
        card.path_key.click()                                     # 路径关键帧 at 0 ms
        assert [row[0] for row in _source(card)['keys']] == [0]
        page.timeline.set_playhead(2000)
        card.refresh()
        start = _at(card, *SQUARE[2])
        _drag(page, start, start+QPointF(40, 30))
        keys = _source(card)['keys']
        assert [row[0] for row in keys] == [0, 2000] and page.undo_stack.count() == 6
        first, second = keys[0][1]['pts'][2][:2], keys[1][1]['pts'][2][:2]
        assert first == pytest.approx(list(SQUARE[2])) and second != pytest.approx(first)
        page.timeline.set_playhead(1000)
        card.refresh()
        assert editor.pens[0]['pts'][2][:2] == pytest.approx([(a+b)/2 for a, b in zip(first, second)], abs=1e-3)
        # A vertex added between the keys goes into both, where it was clicked: every outline stays.
        before = _source(card)
        shown = cs.sample_path(before, 1000)
        curve = cs._segment(shown['pts'], 2, True)
        _click(page, _at(card, *cs.cubic_point(curve, .5)))
        after = _source(card)
        assert [row[0] for row in after['keys']] == [0, 2000], 'no key of its own'
        assert all(len(row[1]['pts']) == 5 for row in after['keys'])
        for old, new in zip(before['keys'], after['keys']):
            assert _gap(new[1], old[1]) < .05
        assert _gap(cs.sample_path(after, 1000), shown) < .05
        assert _gap(cs.sample_path(after, 500), cs.sample_path(before, 500)) < .05


def test_one_handle_drag_step_is_quick_on_a_long_path(tmp_path, monkeypatch):
    """M1-3: about 10 ms or less per step of a handle drag on the GUI thread, the compositor's own
    redraw left out (it is stubbed): a smooth path of 200 vertices."""
    with shape_page(tmp_path, monkeypatch) as (page, card):
        editor = card.editor
        assert editor.start()
        rows = []
        for index in range(200):
            angle = 2*math.pi*index/200
            x, y = 240+110*math.cos(angle), 135+110*math.sin(angle)
            dx, dy = -math.sin(angle)*1.15, math.cos(angle)*1.15
            rows.append([x, y, x-dx, y-dy, x+dx, y+dy])
        assert card.add_path(dict(closed=True, pts=rows), '测试路径') == 0
        card.refresh()
        scene = page.video_compositor
        vertex = rows[50]
        _click(page, _at(card, *vertex[:2]))
        assert editor.selected_vertex() == (0, 50)
        grip = _at(card, *vertex[4:6])
        assert editor._hit(editor._space(), grip.x(), grip.y()) == ('handle', 0, 50, 4)
        monkeypatch.setattr(page, '_sync_video_compositor', lambda *_args, **_kwargs: None)
        monkeypatch.setattr(scene, '_redraw_now', lambda: None)
        _send(scene, QEvent.Type.MouseButtonPress, grip)
        took = []
        for step in range(1, 51):
            point = grip+QPointF(3+step*.7, step*.5)
            began = time.perf_counter()
            _send(scene, QEvent.Type.MouseMove, point)
            took.append((time.perf_counter()-began)*1000)
        _send(scene, QEvent.Type.MouseButtonRelease, point)
        median = statistics.median(took)
        print(f'handle drag step on 200 vertices: median {median:.2f} ms, max {max(took):.2f} ms')
        assert median <= 10, took
        row = _source(card)['pts'][50]
        assert row[4:6] == pytest.approx(_layer(card, point), abs=1e-3) and page.undo_stack.count() == 2
