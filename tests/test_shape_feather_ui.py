"""2026-12-11 (motion workbench M4): 羽化 on the shape card and the feather tool on the picture.

The number and its key on the card; on the picture a dot per vertex: a drag widens the whole shape, with
Shift only that vertex, back on the outline there is none; a rectangle becomes a path when one corner is
to differ; the line drawn is where the kernel's picture really ends.
"""
import math

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtWidgets import QWidget

from tests.layer_parity import SIZE
from tests.test_shape_pen_editor import SQUARE, _at, _draw, _send, shape_page
from twobyteasr.playback import gpu_engine
from twobyteasr.studio import shape_feather_tool as tool
from twobyteasr.timeline import content_shapes as cs

pytestmark = pytest.mark.skipif(not getattr(gpu_engine.module(), 'SHAPE_MAX_FEATHER', None), reason='the kernel has no feather')
SHIFT, NONE = Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.NoModifier


def row_key(page):
    return page.findChild(QWidget, 'video_shape_row_key_feather')


def item_of(page):
    return cs.layer_of(page._selected_video_clip()[1].effects)['doc']['items'][0]


def drag_dot(page, card, key, by, modifiers=NONE):
    """Drag a vertex's dot ``by`` layer pixels outwards; returns the item while the button is still down."""
    layout = card.editor.feather.layout()
    (x, y), normal = layout.spot(key), layout.dots[key][1]
    scene = page.video_compositor
    start = _at(card, x, y)
    end = _at(card, x+normal[0]*by, y+normal[1]*by)
    _send(scene, QEvent.Type.MouseButtonPress, start, modifiers=modifiers)
    for step in (.3, .7, 1.):
        _send(scene, QEvent.Type.MouseMove, start+(end-start)*step, modifiers=modifiers)
    _send(scene, QEvent.Type.MouseButtonRelease, end, modifiers=modifiers)


def test_the_number_and_its_key(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, 'ellipse') as (page, card):
        assert page.findChild(QWidget, 'video_shape_feather_tool') is not None
        card.spins[cs.FEATHER].setValue(24.)
        card.spins[cs.FEATHER].editingFinished.emit()
        assert item_of(page)['feather']['width'] == 24. and page.undo_stack.count() == 1
        row_key(page).click()
        assert [row[:2] for row in item_of(page)['feather']['keys']] == [[0, 24.]] and row_key(page).state == 'on'
        row_key(page).click()
        assert item_of(page)['feather'] == dict(width=24., keys=[])
        page.undo_stack.undo(); page.undo_stack.undo(); page.undo_stack.undo()
        assert 'feather' not in item_of(page) and card.spins[cs.FEATHER].value() == 0.


def test_a_drag_widens_the_whole_shape_and_shift_one_point(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch) as (page, card):
        assert card.editor.start()
        _draw(page, card, SQUARE)
        page.undo_stack.clear()
        assert card.editor.set_tool('feather')
        drag_dot(page, card, (0, 2), 30.)
        item = item_of(page)
        assert item['feather']['width'] == pytest.approx(30., abs=1.) and cs.shares_of(item['paths'][0]) == [1.]*4
        assert page.undo_stack.count() == 1
        drag_dot(page, card, (0, 0), 15., SHIFT)
        item = item_of(page)
        assert item['feather']['width'] == pytest.approx(30., abs=1.)
        assert cs.shares_of(item['paths'][0]) == pytest.approx([1.5, 1., 1., 1.], abs=.06)
        drag_dot(page, card, (0, 0), 15.)                       # the whole shape again: the shares stay
        item = item_of(page)
        assert item['feather']['width'] == pytest.approx(40., abs=1.5) and cs.shares_of(item['paths'][0])[0] == pytest.approx(1.5, abs=.06)
        drag_dot(page, card, (0, 1), -200.)                     # past the outline: none
        assert 'feather' not in item_of(page)
        assert page.undo_stack.count() == 4


def test_one_corner_of_a_rectangle_makes_it_a_path(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, 'rect') as (page, card):
        assert card.editor.set_tool('feather') and item_of(page)['paths'][0]['type'] == 'rect'
        drag_dot(page, card, (0, 0), 20., SHIFT)
        source = item_of(page)['paths'][0]
        assert source['type'] == 'path' and cs.shares_of(source)[0] == 1. and set(cs.shares_of(source)[1:]) == {0.}
        assert item_of(page)['feather']['width'] == pytest.approx(20., abs=1.)
        page.undo_stack.undo()
        assert item_of(page)['paths'][0]['type'] == 'rect' and 'feather' not in item_of(page)


def test_a_keyed_width_gets_a_key_where_it_is_dragged(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, 'ellipse') as (page, card):
        card.spins[cs.FEATHER].setValue(10.)
        card.spins[cs.FEATHER].editingFinished.emit()
        row_key(page).click()
        card.editor.set_tool('feather')
        page.timeline.playhead_ms = 400
        page._sync_video_compositor(400)
        card.refresh()
        drag_dot(page, card, (0, 0), 20.)
        keys = item_of(page)['feather']['keys']
        assert [row[0] for row in keys] == [0, 400] and keys[0][1] == 10. and keys[1][1] == pytest.approx(30., abs=1.)


def line_items():
    star = dict(type='star', cx=240., cy=135., points=5, outer=80., inner=36., rotation=0., round_outer=0., round_inner=0.)
    wide = dict(cs.source_to_path(dict(type='rect', cx=240., cy=135., w=160., h=90., r=0.)))
    wide = cs.set_feather(dict(type='path', **wide), 0, [0., 1., 2., 1.])
    return dict(star=[star], path=[wide], ring=[dict(type='ellipse', cx=240., cy=135., rx=90., ry=90.),
                                                dict(type='ellipse', cx=240., cy=135., rx=50., ry=50., reverse=True)])


@pytest.mark.parametrize('name', ['star', 'path', 'ring'])
def test_the_line_is_where_the_picture_ends(name):
    layer = cs.new_layer(*SIZE)
    item = layer['doc']['items'][0]
    item['paths'] = line_items()[name]
    item['stroke']['on'] = False
    item['fill']['rule'] = 'evenodd'
    item['feather'] = dict(width=18., keys=[])
    layer = cs.layer_of(dict(contentLayer=layer))
    assert layer is not None
    runs = tool.Layout(layer['doc']['items'][0], 0).line()
    assert runs
    data = bytes(gpu_engine.module().render_shapes(cs.frame_json(layer, 0), *SIZE, 'bgra_straight'))
    alpha = np.frombuffer(data, np.uint8).reshape(SIZE[1], SIZE[0], 4)[:, :, 3]
    touched = alpha > 0
    spots = np.array([spot for run in runs for spot in run])
    rows, columns = np.nonzero(touched)
    solid = np.nonzero(alpha == 255)
    for x, y in spots[::max(1, len(spots)//60)]:
        near = np.hypot(columns+.5-x, rows+.5-y)
        assert near.min() < 4.5, (name, x, y)                   # the picture reaches it (its last bit is under 1/255) …
        if np.hypot(solid[1]+.5-x, solid[0]+.5-y).min() < 9.:    # by a corner with no feather it ends at once
            continue
        patch = alpha[max(0, int(y)-1):int(y)+2, max(0, int(x)-1):int(x)+2]
        assert patch.max() < 30, (name, x, y, patch.max())      # … and has all but faded there
    # … and all the way round: no part of the picture's end is without it.
    padded = np.pad(touched, 1)
    faint = touched & ~(padded[:-2, 1:-1] & padded[2:, 1:-1] & padded[1:-1, :-2] & padded[1:-1, 2:])
    for row, column in np.argwhere(faint)[::7]:
        assert np.hypot(spots[:, 0]-column-.5, spots[:, 1]-row-.5).min() < 9., (name, column, row)


def test_the_line_stays_quick_on_a_large_path():
    import time
    points = [[240+90*math.cos(i/40*math.tau), 135+90*math.sin(i/40*math.tau), 0., 0., 0., 0.] for i in range(40)]
    points = [[x, y, x, y, x, y] for x, y, *_ in points]
    layer = cs.new_layer(*SIZE)
    item = layer['doc']['items'][0]
    item['paths'] = [dict(type='path', closed=True, pts=points)]
    item['feather'] = dict(width=30., keys=[])
    started = time.perf_counter()
    for _ in range(5):
        assert tool.Layout(item, 0).line()
    assert (time.perf_counter()-started)/5 < .12
