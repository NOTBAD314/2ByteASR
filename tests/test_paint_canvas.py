"""Drawing on the picture (motion workbench M3): strokes, undo, interruptions, tools, keys, the onion skin."""
from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtTest import QTest

from tests.paint_page import LIFT, MOVE, PRESS, at, click, draw, drag, kernel_or_skip, key, mouse, paint_page, pen, pixels, settle, shot, strokes, wave
from twobyteasr.playback import content_layer
from twobyteasr.playback import paint_store as ps
from twobyteasr.timeline import content_paint as cp
from tests.studio_layers import save_page

CONTROL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier


@pytest.fixture(autouse=True)
def kernel():
    kernel_or_skip()


def test_a_pen_stroke_is_one_undo_step_and_undo_takes_it_away(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        assert not strokes(card)
        draw(page, card)
        assert page.undo_stack.count() == 1 and page.undo_stack.undoText().endswith('画一笔')
        assert len(strokes(card)) == 1 and card.editor.buffer.taken == 41 and len(strokes(card)[0]['samples']) >= 41
        assert pixels(card)[..., 3].max() > 200
        draw(page, card, wave(middle=60, high=20))
        assert page.undo_stack.count() == 2 and len(strokes(card)) == 2
        page.undo_stack.undo()
        assert len(strokes(card)) == 1
        page.undo_stack.undo()
        assert not strokes(card) and pixels(card)[..., 3].max() == 0
        page.undo_stack.redo()
        assert len(strokes(card)) == 1
        shot(page, 'page')


def test_every_event_is_kept_and_drawn_at_most_once_per_display_frame(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        editor = card.editor
        points = wave(count=300)
        pen(page, PRESS, at(card, *points[0]), time=1000)
        assert editor.busy and editor.buffer.frames == 1            # the dot, at once
        for number, point in enumerate(points[1:], 1):
            pen(page, MOVE, at(card, *point), time=1000 + number * 2)
        assert editor.buffer.frames == 1 and len(editor.buffer.waiting) == 299      # nothing is drawn inside an event
        pen(page, LIFT, at(card, *points[-1]), pressure=0., time=1600)
        assert editor.buffer.taken == 301 and editor.buffer.frames == 2 and len(editor.timings) == 2
        assert len(strokes(card)[0]['samples']) >= 301


def test_pressure_tilt_rotation_and_time_reach_the_stored_stroke(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        card._pen(smoothing='none')
        points = [(100., 100.), (140.25, 110.5), (200., 130.)]
        for kind, spot, pressure, time in ((PRESS, 0, .25, 1000), (MOVE, 1, .75, 1010), (MOVE, 2, .5, 1030), (LIFT, 2, 0., 1040)):
            pen(page, kind, at(card, *points[spot]), pressure=pressure, tilt=(20, -30), rotation=45, time=time)
        rows = strokes(card)[0]['samples']
        assert abs(rows[1][0] / 64 - 140.25) < .1 and abs(rows[1][1] / 64 - 110.5) < .1       # sub-pixel
        assert [round(row[2] / 1024, 2) for row in rows[:3]] == [.25, .75, .5] and rows[-1][2] == 512   # the lift keeps the weight
        assert all(row[3:6] == [20, -30, 45] for row in rows)
        assert [row[6] for row in rows[:3]] == [0, 10, 20]


def test_the_mouse_draws_with_a_weight_of_its_own(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        for step in range(21):
            kind = QEvent.Type.MouseMove if step else QEvent.Type.MouseButtonPress
            mouse(page, kind, at(card, 100 + step * 14, 100 + step * 4))
            QTest.qWait(2)                  # these events carry no time of their own
        assert card.editor.busy
        mouse(page, QEvent.Type.MouseButtonRelease, at(card, 380, 180))
        assert page.undo_stack.count() == 1 and card.editor.buffer.taken == 22
        stroke = strokes(card)[0]
        assert len(stroke['samples']) >= 21 and stroke['samples'][0][2] > 0
        mouse(page, QEvent.Type.MouseButtonPress, at(card, 50, 50), button=Qt.MouseButton.RightButton)
        assert not card.editor.busy


def wintab(card):
    """A stand-in WinTab driver for the picture, and ``send(x, y, weight)`` in layer pixels: one packet of its pen."""
    from tests.test_paint_wintab import Driver
    from twobyteasr.studio.wintab_input import WinTabPen
    scene, driver = card.editor.scene(), Driver()
    card.editor.wintab.close()
    card.editor.wintab = WinTabPen(card.editor, library=driver, origin=lambda _window: (0, 0))
    assert card.editor.start('brush') and card.editor.wintab.context is not None
    corner, ticks = scene.mapTo(scene.window(), scene.rect().topLeft()), iter(range(5000, 10 ** 6, 5))

    def send(x, y, weight, **options):
        spot = at(card, x, y)
        driver.send(corner.x() + spot.x(), corner.y() + spot.y(), weight, time=next(ticks), **options)
    return driver, send


def test_a_pen_that_comes_as_a_mouse_has_its_weight_from_wintab(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        card._pen(smoothing='none')
        driver, send = wintab(card)
        record, kinds = card.pen.record, []
        monkeypatch.setattr(card.pen, 'record', lambda mouse: (kinds.append(record(mouse)['pressure']), record(mouse))[1])
        send(100, 100, 1000)
        mouse(page, QEvent.Type.MouseButtonPress, at(card, 100, 100))
        assert card.editor.busy and card.editor.pen['wintab'] and not card.editor.pen['mouse']
        for step in range(1, 11):               # two packets for every mouse event: both count
            send(100 + step * 20 - 10, 100, 1000 + step * 600 - 300)
            send(100 + step * 20, 100, 1000 + step * 600)
            mouse(page, QEvent.Type.MouseMove, at(card, 100 + step * 20, 100))
        send(300, 100, 0)
        mouse(page, QEvent.Type.MouseButtonRelease, at(card, 300, 100))
        stroke = strokes(card)[0]
        weights = [row[2] for row in stroke['samples']]
        assert kinds == ['device'] and page.undo_stack.count() == 1 and card.editor.buffer.taken == 22
        assert weights[0] < 200 and max(weights) > 800 and weights[-1] > 800, 'it presses harder, and the lift does not thin it out'
        assert abs(stroke['samples'][0][0] / 64 - 100) < 1 and abs(stroke['samples'][-1][0] / 64 - 300) < 1
        # no packets: a mouse's, with a weight made up from its speed
        card.editor.wintab.seen = -1e9
        drag(page, at(card, 100, 200), at(card, 300, 200))
        assert len(strokes(card)) == 2 and kinds == ['device', 'simulate']
        # the context is off while no brush is in the hand
        card.editor.set_tool('paint_select')
        assert driver.calls[-1] == 'off'
        card.editor.set_tool('eraser')
        assert 'on' in driver.calls[-2:]
        card.editor.stop()
        assert driver.calls[-1] == 'off'


def test_the_eraser_end_over_wintab_erases_and_an_interrupted_stroke_leaves_nothing(tmp_path, monkeypatch):
    from twobyteasr.studio.wintab_input import TPS_INVERT
    with paint_page(tmp_path, monkeypatch) as (page, card):
        card._pen(smoothing='none')
        driver, send = wintab(card)
        draw(page, card, [(60., 135.), (240., 135.), (420., 135.)])
        before = pixels(card)[..., 3].sum()
        for kind, x in ((QEvent.Type.MouseButtonPress, 150), (QEvent.Type.MouseMove, 240), (QEvent.Type.MouseButtonRelease, 330)):
            send(x, 135, 6000, status=TPS_INVERT)
            if x == 330:
                send(x, 135, 0, status=TPS_INVERT)
            mouse(page, kind, at(card, x, 135))
        assert strokes(card)[1]['blend'] == 'erase' and pixels(card)[..., 3].sum() < before * .8 and card.editor.tool == 'brush'
        # Ctrl+Z with the pen down, the pen drawn on over the picture, and the next stroke at once
        send(60, 40, 4000)
        mouse(page, QEvent.Type.MouseButtonPress, at(card, 60, 40))
        assert card.editor.pen['wintab']
        key(page, Qt.Key.Key_Z, CONTROL)
        assert not card.editor.busy and len(strokes(card)) == 2
        for x in (80, 120):
            send(x, 40, 4000)
        mouse(page, QEvent.Type.MouseMove, at(card, 120, 40))
        for x, weight in ((140, 4000), (140, 0), (300, 0)):     # these come after the release
            send(x, 40, weight)
        mouse(page, QEvent.Type.MouseButtonRelease, at(card, 140, 40))
        monkeypatch.setattr('twobyteasr.studio.wintab_input.sleep', lambda _seconds: send(300, 220, 5000))
        mouse(page, QEvent.Type.MouseButtonPress, at(card, 300, 220))
        for x in (330, 360):
            send(x, 220, 5000)
            mouse(page, QEvent.Type.MouseMove, at(card, x, 220))
        send(360, 220, 0)
        mouse(page, QEvent.Type.MouseButtonRelease, at(card, 360, 220))
        rows = strokes(card)[2]['samples']
        assert abs(rows[0][0] / 64 - 300) < 1 and abs(rows[0][1] / 64 - 220) < 1 and abs(rows[-1][0] / 64 - 360) < 1
        # the driver breaks under the pen: the line goes on where the mouse says
        send(60, 60, 6000)
        mouse(page, QEvent.Type.MouseButtonPress, at(card, 60, 60))

        def broken(*_arguments):
            raise OSError('access violation')
        driver.WTPacketsGet = broken
        for x in (100, 160):
            mouse(page, QEvent.Type.MouseMove, at(card, x, 60))
        mouse(page, QEvent.Type.MouseButtonRelease, at(card, 200, 60))
        rows = strokes(card)[3]['samples']
        assert abs(rows[-1][0] / 64 - 200) < 1 and rows[-1][2] == rows[0][2]


def test_the_other_end_of_the_pen_erases(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card)
        before = int((pixels(card)[..., 3] > 0).sum())
        draw(page, card, [(240., 60.), (240., 210.)], eraser=True, lift=False)
        assert card.editor.stroke.in_place and content_layer.live is not None
        settle()
        pen(page, LIFT, at(card, 240, 210), eraser=True)
        assert content_layer.live is None
        assert [stroke['blend'] for stroke in strokes(card)] == ['normal', 'erase']
        assert int((pixels(card)[..., 3] > 0).sum()) < before and pixels(card)[135, 240, 3] == 0
        assert page.undo_stack.undoText().endswith('擦一笔')
        assert card.editor.tool == 'brush'


def test_the_button_on_the_pen_takes_the_colour_under_it(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card)
        card._pen(colour='#101010')
        for _ in range(100):                # the film is decoded and the picture with the stroke composed
            QTest.qWait(50)
            if all(card.editor.colour_at(at(card, *spot)) is not None for spot in ((148, 85), (100, 60))):
                break
        assert pen(page, PRESS, at(card, 148, 85), button=Qt.MouseButton.RightButton)
        assert not card.editor.busy and page.undo_stack.count() == 1
        seen = [int(card.pen.colour[at:at + 2], 16) for at in (1, 3, 5)]
        assert np.abs(np.array(seen) - (0xff, 0xd2, 0x5a)).max() <= 3, card.pen.colour
        card.editor.start('picker')
        click(page, at(card, 100, 60))                          # the film: its yellow block
        assert card.editor.tool == 'brush'


def test_without_a_tool_the_pen_is_a_mouse(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch, start=None) as (page, card):
        assert not pen(page, PRESS, QPointF(100, 100)) and not card.editor.busy
        card.editor.start('paint_select')
        assert not pen(page, PRESS, QPointF(100, 100))


def test_shift_draws_one_straight_line(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card, wave(), modifiers=SHIFT)
        rows = np.array(strokes(card)[0]['samples'], float)
        assert page.undo_stack.count() == 1 and np.abs(rows[:, 1] / 64 - 135).max() < 1
        assert abs(rows[0][0] / 64 - 60) < 1 and abs(rows[-1][0] / 64 - 420) < 1 and len(set(rows[:, 2])) == 1


def test_a_blank_layer_gets_its_drawing_in_the_same_step(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        count = len(card.stored_layer()['doc']['drawings'])
        page.paint_card.set_frame_by_frame(True)
        card.sheet_box._blank()
        cells = card.stored_layer()['doc']['sheet']['cells']
        index = card.sheet_box.index()
        assert cells[index]['drawing'] is None
        steps = page.undo_stack.count()
        draw(page, card)
        assert page.undo_stack.count() == steps + 1
        layer = card.stored_layer()
        made = layer['doc']['sheet']['cells'][index]['drawing']
        assert made is not None and len(layer['doc']['drawings']) >= count
        assert len(card.strokes_here()) == 1 and card.strokes_here()[0]['duration'] == 'constant'
        page.undo_stack.undo()
        assert card.stored_layer()['doc']['sheet']['cells'][index]['drawing'] is None


def test_the_step_does_not_grow_with_the_stroke(tmp_path, monkeypatch):
    """What undo, autosave and the journal hold of a stroke is a name, not its points."""
    import json
    with paint_page(tmp_path, monkeypatch) as (page, card):
        sizes = []
        for count in (5, 4000):
            draw(page, card, wave(count=count), step=1)
            sizes.append(len(json.dumps(card.stored_layer())))
        assert abs(sizes[1] - sizes[0]) < 60 and sizes[1] < 1200


def test_undo_under_the_pen_keeps_the_stroke_for_redo(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card, lift=False)
        assert key(page, Qt.Key.Key_Z, CONTROL)
        assert not card.editor.busy and not strokes(card) and page.undo_stack.canRedo()
        page.undo_stack.redo()
        assert len(strokes(card)) == 1
        draw(page, card, wave(middle=60, high=20), lift=False, start=3000)
        assert key(page, Qt.Key.Key_Z, CONTROL)
        assert len(strokes(card)) == 1 and page.undo_stack.index() == 1, 'one key, one step: the finished stroke stays'
        assert key(page, Qt.Key.Key_Z, CONTROL) and not strokes(card), 'the next one is an ordinary undo'
        page.undo_stack.redo()
        draw(page, card, lift=False, start=5000)
        assert key(page, Qt.Key.Key_Escape)
        assert not card.editor.busy and card.editor.active and len(strokes(card)) == 1


@pytest.mark.parametrize('how', ['tool', 'clip', 'deactivate', 'stop'])
def test_an_interruption_keeps_what_was_drawn(tmp_path, monkeypatch, how):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        paint = page._selected_video_clip()
        draw(page, card, lift=False)
        if how == 'tool':
            card.editor.start('eraser')
        elif how == 'stop':
            card.editor.stop()
        elif how == 'deactivate':
            from PySide6.QtWidgets import QApplication
            QApplication.sendEvent(page.video_compositor, QEvent(QEvent.Type.WindowDeactivate))
            settle()
        else:
            other = next((track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id != paint[1].id)
            page._video_clip_selected(other[0].id, other[1].id)
            settle()
        assert not card.editor.busy and content_layer.live is None
        layer = cp.layer_of(paint[1].effects)
        assert len(ps.get_strokes(layer['doc']['drawings'][0]['strokes'])) == 1
        assert page.undo_stack.count() == 1


def test_a_save_during_a_stroke_saves_the_finished_ones_and_the_stroke_goes_on(tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project_controller import load_project, save_project
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card)
        points = wave(middle=60, high=20)
        draw(page, card, points, lift=False, start=5000)
        path = save_page(page, tmp_path / 'during.2byteproj')
        assert card.editor.busy
        pen(page, LIFT, at(card, *points[-1]), time=9000)
        assert len(strokes(card)) == 2
        saved = load_project(path)
        saved = saved[0] if isinstance(saved, tuple) else saved
        clip = next(clip for track in saved.video_tracks for clip in track.clips if cp.has_paint(clip.effects))
        assert len(ps.get_strokes(cp.layer_of(clip.effects)['doc']['drawings'][0]['strokes'])) == 1


def test_leaving_the_project_asks_about_the_stroke_under_the_pen(tmp_path, monkeypatch):
    from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card, lift=False)
        asked = []
        ProjectDirtyGuard(page).confirm('关闭', choice_provider=lambda action: asked.append(page.undo_stack.count()) or DirtyGuardChoice.CANCEL)
        assert asked == [1] and not card.editor.busy and len(strokes(card)) == 1


def test_a_stroke_belongs_to_the_moment_it_began_also_when_the_film_moves_on(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        card.set_frame_by_frame(True)
        card.sheet_box._new(0)                      # a second cell, the playhead on it
        second = card.source_ms()
        card.go_cell(0)
        draw(page, card, lift=False)
        page._seek(second / 1000)
        settle()
        assert card.editor.busy
        pen(page, LIFT, at(card, 420, 135))
        layer = card.stored_layer()
        sheet = layer['doc']['sheet']['cells']
        first, other = (cp.drawing_of(layer, sheet[index]['drawing']) for index in (0, 1))
        assert len(ps.get_strokes(first['strokes'])) == 1 and other['strokes'] is None


def test_drawing_works_while_the_film_plays(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        scene = page.video_compositor
        scene._paused = False
        assert scene._crop_editing() is card.editor
        draw(page, card)
        scene._paused = True
        assert len(strokes(card)) == 1


def test_written_strokes_show_to_their_end_after_the_lift(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        card.set_appear('write_on')
        draw(page, card, step=10)
        stroke = strokes(card)[0]
        assert stroke['duration'] == 'write_on' and stroke['t0'] == 0
        assert card.source_ms() >= cp.recorded_ms(stroke) and cp.stroke_part(stroke, card.source_ms(), 12.) is not None
        now = card.source_ms()
        draw(page, card, wave(middle=60, high=20), start=9000)
        assert strokes(card)[1]['t0'] == now                    # the next one goes on from there
        assert pixels(card, now / 2)[..., 3].sum() < pixels(card, now)[..., 3].sum()


def test_strokes_are_chosen_changed_and_deleted(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card, [(60., 60.), (420., 60.)])
        draw(page, card, [(60., 200.), (420., 200.)])
        first, second = (stroke['id'] for stroke in strokes(card))
        card.editor.start('paint_select')
        click(page, at(card, 240, 61))
        assert card.chosen == {first}
        click(page, at(card, 240, 201), modifiers=SHIFT)
        assert card.chosen == {first, second}
        click(page, at(card, 240, 130))
        assert not card.chosen
        drag(page, at(card, 30, 150), at(card, 300, 240))
        assert card.chosen == {second}
        steps = page.undo_stack.count()
        card.set_colour('#00aaff')
        card.changed('size', 30., False)
        assert page.undo_stack.count() == steps + 2
        assert [(stroke['color'], stroke['size']) for stroke in strokes(card)][1] == ('#00aaff', 30.)
        assert strokes(card)[0]['color'] != '#00aaff' and card.chosen == {second}
        assert key(page, Qt.Key.Key_Delete) and [stroke['id'] for stroke in strokes(card)] == [first]
        page.undo_stack.undo()
        assert len(strokes(card)) == 2
        key(page, Qt.Key.Key_A, CONTROL)
        assert card.chosen == {first, second}
        assert key(page, Qt.Key.Key_Escape) and not card.chosen and card.editor.active


def test_a_dragged_number_is_shown_and_stored_once(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card)
        card.editor.start('paint_select')
        card.editor.choose_all()
        before, steps, plain = strokes(card), page.undo_stack.count(), pixels(card)
        for size in (20., 30., 44.):
            card.changed('size', size, True)
        assert strokes(card) == before and page.undo_stack.count() == steps and (pixels(card) != plain).any()
        card.changed('size', None, False)
        assert strokes(card)[0]['size'] == 44. and page.undo_stack.count() == steps + 1 and content_layer.live is None


def test_the_keys_of_the_tools(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        size = card.pen.size()
        assert key(page, Qt.Key.Key_BracketRight) and card.pen.size() > size
        assert key(page, Qt.Key.Key_BracketLeft) and card.pen.size() == size
        for code, tool in ((Qt.Key.Key_E, 'eraser'), (Qt.Key.Key_V, 'paint_select'), (Qt.Key.Key_I, 'picker'), (Qt.Key.Key_B, 'brush')):
            assert key(page, code) and card.editor.tool == tool
        assert key(page, Qt.Key.Key_Escape) and not card.editor.active


def test_a_damaged_drawing_says_so_and_takes_no_stroke(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card)
        value = card.stored_layer()['doc']['drawings'][0]['strokes']
        ps.forget()
        ps.files_of(value)
        for path in ps.library_root().rglob('*'):
            if path.is_file() and not path.name.endswith('.myb'):
                path.unlink()
        ps.forget()
        card._checked = None
        card.refresh()
        assert '找不到' in card.trouble.text() and card.trouble.isVisibleTo(card.card)
        draw(page, card)
        assert not card.editor.busy and page.undo_stack.count() == 1
        shot(card.card, 'card-missing')


def test_without_a_kernel_the_card_says_so(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        monkeypatch.setattr(ps, 'available', lambda: False)
        card.refresh()
        assert '内核' in card.trouble.text() and not card.pages.isEnabled()
        draw(page, card)
        assert not card.editor.busy and page.undo_stack.count() == 0
