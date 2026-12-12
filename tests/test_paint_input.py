"""The pen's events on their way to the kernel (motion workbench M3): readings, stamps, display frames, and the
place on the layer under a clip that is moved, turned, scaled, cropped and carried by a parent."""
from __future__ import annotations

import math

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.paint_page import LIFT, MOVE, PRESS, at, draw, kernel_or_skip, paint_page, pen, pixels, settle, strokes
from twobyteasr.studio.paint_input import CONTINUED_MS, PenBuffer, Reading, spread


def row(time, x=0.):
    return Reading(x, 0., .5, 0., 0., 0., time)


def test_readings_that_share_a_stamp_are_spread_over_the_time_before_it():
    assert [item.time for item in spread([row(10.), row(16.), row(16.), row(16.)])] == [10., 12., 14., 16.]
    assert [item.time for item in spread([row(20.), row(20.)], 16.)] == [18., 20.]
    late = [item.time for item in spread([row(16.), row(16.), row(20.)], 16.)]      # the rest of a stamp drawn already
    assert late == [16. + CONTINUED_MS, 16. + 2 * CONTINUED_MS, 20.]
    assert [item.time for item in spread([row(5.), row(5.)])] == [5. - CONTINUED_MS, 5.]
    back = spread([row(3.)], 16.)                                                   # a clock that went back
    assert back[0].time > 16.


def test_the_buffer_gives_out_one_batch_per_display_frame():
    QApplication.instance() or QApplication([])
    buffer, batches = PenBuffer(), []
    buffer.ready.connect(batches.append)
    buffer.begin()
    buffer._interval = 40.
    buffer.put(row(1.))
    buffer.flush()
    for number in range(50):
        buffer.put(row(2. + number, number))
    QTest.qWait(10)
    assert [len(batch) for batch in batches] == [1]             # its display frame is not over
    QTest.qWait(60)
    assert [len(batch) for batch in batches] == [1, 50] and buffer.taken == 51 and buffer.frames == 2
    assert [item.x for item in batches[1]] == list(range(50))
    buffer.flush()
    assert len(batches) == 2                                    # nothing waits: nothing is given out


def turned(clip):
    clip.transform.position_x, clip.transform.position_y = .42, .58
    clip.transform.scale_x = clip.transform.scale_y = .7
    clip.transform.rotation = 32.


@pytest.mark.parametrize('crop', [False, True])
@pytest.mark.parametrize('parent', [False, True])
def test_the_pen_lands_where_it_points_on_a_turned_clip(tmp_path, monkeypatch, crop, parent):
    kernel_or_skip()

    def change(clip):
        turned(clip)
        if crop:
            clip.effects = dict(clip.effects, crop=dict(shape='rect', left=.1, top=.1, right=.1, bottom=.1))
    with paint_page(tmp_path, monkeypatch, change=change, start=None) as (page, card):
        if parent:
            from tests.studio_layers import add_adjustment, select
            from twobyteasr.timeline import parenting
            track, clip = page._selected_video_clip()
            _other, control = add_adjustment(page)
            control.transform.rotation, control.transform.position_x = 20., .6
            clip.effects = dict(clip.effects, **{parenting.KEY: control.id})
            select(page, track, clip)
            page._sync_video_compositor(0)
            settle()
        assert card.editor.start('brush')
        space = card.editor._space()
        assert abs(space.scale() - .7 * page.video_compositor.height() / 270) < .15
        card._pen(smoothing='none')
        points = [(120.5, 100.25), (240., 135.), (330.75, 180.5)]
        assert math.hypot(at(card, 0, 0).x() - at(card, 100, 0).x(), at(card, 0, 0).y() - at(card, 100, 0).y()) > 1
        for number, point in enumerate(points):
            pen(page, MOVE if number else PRESS, at(card, *point), time=1000 + number * 10)
        pen(page, LIFT, at(card, *points[-1]), time=1040)
        stored = [(one[0] / 64, one[1] / 64) for one in strokes(card)[0]['samples']]
        for found, wanted in zip(stored, points):
            assert math.dist(found, wanted) < .1
        assert pixels(card)[135, 240, 3] > 200


def test_high_resolution_places_survive(tmp_path, monkeypatch):
    """A pen reports between the pixels; a mouse event does too."""
    kernel_or_skip()
    with paint_page(tmp_path, monkeypatch) as (page, card):
        card._pen(smoothing='none')
        scene, spot = page.video_compositor, at(card, 200, 100)
        for kind, dx in ((QEvent.Type.MouseButtonPress, 0.), (QEvent.Type.MouseMove, .25), (QEvent.Type.MouseMove, .5),
                         (QEvent.Type.MouseButtonRelease, .5)):
            point = spot + QPointF(dx, 0)
            QApplication.sendEvent(scene, QMouseEvent(kind, point, QPointF(scene.mapToGlobal(point)), Qt.MouseButton.LeftButton,
                                                      Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
            QTest.qWait(3)
        xs = [one[0] for one in strokes(card)[0]['samples']]
        assert len(set(xs)) >= 3 and xs == sorted(xs)


def test_drawing_outside_the_layer_is_no_trouble(tmp_path, monkeypatch):
    kernel_or_skip()
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card, [(-500., -300.), (-400., 900.), (2000., 100.)])
        draw(page, card, [(-500., -300.)])
        assert not card.editor.busy and page.undo_stack.count() >= 1


def test_an_event_without_a_time_does_not_stretch_the_stroke():
    from twobyteasr.studio.paint_input import PenBuffer, Reading
    buffer, seen = PenBuffer(), []
    buffer.ready.connect(seen.extend)
    buffer.begin()
    for time in (5_000_000., 5_000_008., 0., 0., 5_000_030.):
        buffer.put(Reading(1., 1., .5, 0., 0., 0., time))
    buffer.flush()
    times = [item.time for item in seen]
    assert len(times) == 5 and times == sorted(times) and times[-1] - times[0] < 200
