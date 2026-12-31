"""2026-12-09: the 裁剪 and 调整图层 cards. Dragging shows on the canvas, letting go is one undo step.

Since draft B1 (2026-12-09) the four edges are dragged on a picture of the frame (``crop_frame``)
instead of four sliders; what they write is the same.
"""
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import adjustment_transform, layer_crop
from .studio_layers import planted, add_adjustment, letterboxed, select, studio
from .test_w2e_object_mask_and_tracking import await_gui


def current(page):
    return page._selected_video_clip()[1]


def shown_crop(page):
    layers = page._multitrack_preview_layers(int(page.timeline.playhead_ms))
    return next(layer['effects'].get('crop') for layer in layers if layer['clip_id'] == current(page).id)


def open_crop_card(page):
    """The 视频 page with 裁剪 unfolded, so the frame diagram has its real size."""
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    show_tool_panel(page, 'video')
    page.layer_cards.crop_card.set_expanded(True)
    frame = page.layer_cards.crop_frame
    await_gui(lambda: frame.isVisible() and frame.height() == frame.heightForWidth(frame.width()))
    return frame


def mouse(widget, kind, point, held=Qt.MouseButton.LeftButton):
    button = Qt.MouseButton.NoButton if kind == QMouseEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    QApplication.sendEvent(widget, QMouseEvent(kind, QPointF(point), QPointF(widget.mapToGlobal(QPointF(point))),
                                               button, held, Qt.KeyboardModifier.NoModifier))


def drag(frame, edge, dx, dy, steps=3, during=None):
    """Press on an edge's handle, move by (dx, dy) in ``steps`` and let go; ``during`` runs after each move."""
    start = frame.edge_point(edge)
    mouse(frame, QMouseEvent.Type.MouseButtonPress, start)
    for step in range(1, steps + 1):
        mouse(frame, QMouseEvent.Type.MouseMove, start + QPointF(dx * step / steps, dy * step / steps))
        if during is not None:
            during()
    mouse(frame, QMouseEvent.Type.MouseButtonRelease, start + QPointF(dx, dy), Qt.MouseButton.NoButton)


def test_crop_previews_while_dragged_and_is_one_undo_step(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        cards = page.layer_cards
        track = page.project.video_tracks[0]
        select(page, track, track.clips[0])
        frame = open_crop_card(page)
        before = dict(current(page).effects)
        assert not cards.crop_card.isHidden() and cards.layer_card.isHidden()
        assert 'crop' not in before and not cards.crop_reset.isEnabled()
        box = frame.frame_rect()
        seen = []

        def live():
            seen.append(shown_crop(page)['left'])
            assert 'crop' not in current(page).effects and page.undo_stack.count() == 0

        drag(frame, 'left', box.width() * .2, 0, steps=4, during=live)
        assert seen == sorted(seen) and seen[0] > 0 and seen[-1] == pytest.approx(20, abs=.1)
        stored = current(page).effects['crop']
        assert stored == dict(layer_crop.DEFAULT, left=stored['left']) and stored['left'] == pytest.approx(20, abs=.1)
        assert page.undo_stack.count() == 1 and not page._video_effects_preview_overrides
        assert frame.kept_rect().left() == pytest.approx(box.left() + box.width() * stored['left'] / 100, abs=.01)
        cards.crop_spins['left'].editingFinished.emit()              # leaving the field writes nothing more
        assert page.undo_stack.count() == 1
        page.undo_stack.undo()
        assert current(page).effects == before and cards.crop_spins['left'].value() == 0
        page.undo_stack.redo()
        assert cards.crop_spins['left'].value() == stored['left'] and cards.crop_reset.isEnabled()
        cards.crop_reset.click()
        assert current(page).effects == before                       # no key left behind
        assert frame.kept_rect() == frame.frame_rect()


def test_each_edge_of_the_frame_writes_its_own_value(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        track = page.project.video_tracks[0]
        select(page, track, track.clips[0])
        frame = open_crop_card(page)
        box = frame.frame_rect()
        moves = dict(top=(0, box.height() * .1), bottom=(0, -box.height() * .15),
                     left=(box.width() * .05, 0), right=(-box.width() * .25, 0))
        expected = dict(layer_crop.DEFAULT)
        for count, (edge, (dx, dy)) in enumerate(moves.items(), 1):
            drag(frame, edge, dx, dy)
            expected[edge] = round(abs(dx) / box.width() * 100 if dx else abs(dy) / box.height() * 100, 1)
            crop = dict(current(page).effects['crop'])
            assert crop.pop('zoom_to_fill') is False
            assert crop == pytest.approx({k: v for k, v in expected.items() if k != 'zoom_to_fill'}, abs=.11), edge
            assert page.undo_stack.count() == count                  # one step per drag
        pressed_nothing = page.undo_stack.count()
        drag(frame, 'top', 0, 0)                                     # a click on a handle changes nothing
        assert page.undo_stack.count() == pressed_nothing
        middle = frame.kept_rect().center()
        mouse(frame, QMouseEvent.Type.MouseButtonPress, middle)      # inside, away from the edges: no drag
        mouse(frame, QMouseEvent.Type.MouseMove, middle + QPointF(30, 30))
        mouse(frame, QMouseEvent.Type.MouseButtonRelease, middle + QPointF(30, 30), Qt.MouseButton.NoButton)
        assert page.undo_stack.count() == pressed_nothing and frame.dragging is None


def test_opposite_edges_stop_at_each_other_and_typing_moves_an_edge(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        cards = page.layer_cards
        track = page.project.video_tracks[0]
        select(page, track, track.clips[0])
        frame = open_crop_card(page)
        box = frame.frame_rect()
        spin = cards.crop_spins['right']
        spin.setValue(30)                                            # typed: the edge moves at once
        spin.editingFinished.emit()
        assert current(page).effects['crop'] == dict(layer_crop.DEFAULT, right=30.)
        assert frame.kept_rect().right() == pytest.approx(box.left() + box.width() * .7, abs=.01)
        assert frame.edge_point('right').x() == pytest.approx(box.left() + box.width() * .7, abs=.01)
        drag(frame, 'left', box.width() * 2, 0)                      # far past the right edge
        crop = current(page).effects['crop']
        assert crop['left'] + crop['right'] < 100 and crop['left'] == pytest.approx(69, abs=.11)
        assert page.undo_stack.count() == 2
        drag(frame, 'top', 0, box.height() * 3)
        drag(frame, 'bottom', 0, -box.height() * 3)                  # the bottom stops at the top
        crop = current(page).effects['crop']
        assert crop['top'] == pytest.approx(99, abs=.11) and crop['top'] + crop['bottom'] <= 100
        drag(frame, 'right', -box.width() * 3, 0)
        crop = current(page).effects['crop']
        assert 0 <= crop['right'] and crop['left'] + crop['right'] <= 100
        drag(frame, 'left', -box.width() * 3, 0)                     # and never below zero
        assert current(page).effects['crop']['left'] == 0


def test_feather_slider_and_switch_row_keep_their_behaviour(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        cards = page.layer_cards
        track = page.project.video_tracks[0]
        select(page, track, track.clips[0])
        frame = open_crop_card(page)
        drag(frame, 'top', 0, frame.frame_rect().height() * .1)
        assert page.undo_stack.count() == 1
        slider = cards.rows['feather'].slider
        slider.setSliderDown(True)
        for value in (3, 8):
            slider.setValue(value)
            assert shown_crop(page)['feather'] == value and page.undo_stack.count() == 1
        slider.setSliderDown(False)
        assert page.undo_stack.count() == 2 and current(page).effects['crop']['feather'] == 8
        assert cards.crop_card.summary.isVisible()                   # B1: the summary stays in the open header
        cards.fill.click()                                           # edges already cut: only fills
        crop = dict(current(page).effects['crop'])
        assert crop.pop('zoom_to_fill') is True
        assert crop == pytest.approx(dict(left=0., right=0., top=10., bottom=0., feather=8.), abs=.11)
        assert cards.fill.isChecked() and page.undo_stack.count() == 3
        cards.fill.click()
        assert not current(page).effects['crop']['zoom_to_fill'] and not cards.fill.isChecked()
        page.project.video_tracks[0].locked = True
        page._refresh_video_transform_panel()
        assert not frame.isEnabled()
        count = page.undo_stack.count()
        drag(frame, 'top', 0, 20)                                    # a locked track's frame does not drag
        assert page.undo_stack.count() == count and frame.dragging is None
        planted(page)


def test_one_click_removes_the_bars_and_fills_the_canvas(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch, picture=letterboxed) as page:
        cards = page.layer_cards
        track = page.project.video_tracks[0]
        select(page, track, track.clips[0])
        cards.fill.click()
        await_gui(lambda: 'crop' in current(page).effects)
        crop = current(page).effects['crop']
        assert crop['zoom_to_fill'] and crop['left'] == crop['right'] == 0
        assert crop['top'] == pytest.approx(10, abs=1.2) and crop['bottom'] == pytest.approx(10, abs=1.2)
        assert page.undo_stack.count() == 1
        page.undo_stack.undo()
        assert 'crop' not in current(page).effects and not cards.fill.isChecked()


def test_no_bars_still_fills_and_a_locked_track_keeps_its_clip(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        cards = page.layer_cards
        track = page.project.video_tracks[0]
        select(page, track, track.clips[0])
        cards.fill.click()
        await_gui(lambda: 'crop' in current(page).effects)
        assert current(page).effects['crop'] == dict(layer_crop.DEFAULT, zoom_to_fill=True)
        cards.fill.click()
        assert 'crop' not in current(page).effects
        page.project.video_tracks[0].locked = True
        page._refresh_video_transform_panel()
        assert not cards.fill.isEnabled() and not cards.crop_spins['top'].isEnabled()
        count = page.undo_stack.count()
        assert not cards.write_crop(dict(left=30))
        assert 'crop' not in current(page).effects and page.undo_stack.count() == count
        planted(page)


def test_adjustment_layer_has_its_own_card_and_can_become_a_control_layer(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        cards = page.layer_cards
        add_adjustment(page)
        assert cards.crop_card.isHidden() and not cards.layer_card.isHidden()
        assert page.video_chroma_card.isHidden()
        assert all(control.isEnabled() for control in page.video_transform_controls)
        identity = current(page).id
        layers = lambda: {layer['clip_id'] for layer in page._multitrack_preview_layers(100)}
        assert identity in layers() and cards.below.isChecked()

        cards.edge_segments.buttons[1].click()
        assert current(page).effects[adjustment_transform.KEY] == dict(edge_mode='mirror', shutter_angle=0.)
        cards.shutter.setValue(180)
        assert adjustment_transform.KEY in page._video_effects_preview_overrides[identity]
        cards.shutter.editingFinished.emit()
        assert current(page).effects[adjustment_transform.KEY] == dict(edge_mode='mirror', shutter_angle=180.)

        cards.below.click()
        assert current(page).effects['affectBelow'] is False
        assert identity not in layers() and page._selected_control_layer(100)['clip_id'] == identity
        assert not cards.shutter.isEnabled()
        cards.below.click()
        assert 'affectBelow' not in current(page).effects and identity in layers()
        for _ in range(4):
            page.undo_stack.undo()
        assert adjustment_transform.KEY not in current(page).effects

        track = page.project.video_tracks[0]
        select(page, track, track.clips[0])
        assert not cards.crop_card.isHidden() and not page.video_chroma_card.isHidden()


def test_canvas_drag_moves_an_adjustment_layer(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        track, clip = add_adjustment(page)
        page._video_transform_committed(track.id, clip.id, dict(vars(clip.transform), position_x=.6, scale_x=1.2, scale_y=1.2))
        assert current(page).transform.position_x == .6
        layer = next(item for item in page._multitrack_preview_layers(100) if item['clip_id'] == clip.id)
        assert layer['transform']['scale_x'] == 1.2
