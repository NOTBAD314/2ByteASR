"""The 形状 card (2026-12-10, motion workbench M1; laid out after the user's draft 2 on 2026-12-11).

Tags for the layer's shapes, the three pages, the drawing with the numbers on it, the colour popover, the
keyframe tracks and the three-state diamonds, driven as a user would (clicks, drags, boxes, sliders) on an
offscreen Studio page.
"""
import os
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.timeline import content_shapes as cs

from tests.test_shape_pen_editor import shape_page
from tests.studio_layers import planted


def _item(card):
    return card.stored_layer()['doc']['items'][card.item_index]


def _type_into(spin, value):
    spin.setFocus()
    spin.setValue(value)
    spin.editingFinished.emit()
    QApplication.processEvents()


def _shots(card, name):
    """With ``TWOBYTEASR_SHAPE_CARD_SHOTS`` set: the card as a picture there (to look at, not checked)."""
    folder = os.environ.get('TWOBYTEASR_SHAPE_CARD_SHOTS')
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
        QApplication.processEvents()
        card.card.grab().save(str(Path(folder)/f'{name}.png'))


def test_tags_pages_and_every_value_of_a_rectangle(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        assert card.card.isVisible() and [chip.text() for chip in card.tags if chip.isVisible()] == ['矩形 1']
        assert card.add_button.isVisible() and not card.hint.isVisible(), 'the draft: tags and a +, no hint line'
        assert card.tags[0].isChecked() and card.kind_tiles['rect'].isChecked()
        card.add_item('ellipse')
        card.tags[0].click()
        _shots(card, 'shape-page')
        assert card.item_index == 0
        # 形状: size, corner, centre; 宽 / 高 linked keep the ratio
        count = page.undo_stack.count()
        _type_into(card.spins['w'], 300.)
        assert _item(card)['paths'][0]['w'] == pytest.approx(300.) and page.undo_stack.count() == count+1
        before = _item(card)['paths'][0]
        card.link_button.click()
        _type_into(card.spins['w'], 150.)
        after = _item(card)['paths'][0]
        assert after['w'] == pytest.approx(150.) and after['h'] == pytest.approx(before['h']/2)
        _type_into(card.spins['r'], 12.)
        _type_into(card.spins['cx'], 100.)
        source = _item(card)['paths'][0]
        assert source['r'] == pytest.approx(12.) and source['cx'] == pytest.approx(100.)
        # another kind keeps the box: an ellipse inside the rectangle's box, a polygon, a pen path
        box = (source['cx'], source['cy'], source['w'], source['h'])
        card.kind_tiles['ellipse'].click()
        ellipse = _item(card)['paths'][0]
        assert ellipse['type'] == 'ellipse' and (ellipse['cx'], ellipse['cy'], 2*ellipse['rx'], 2*ellipse['ry']) == pytest.approx(box)
        assert card.spins['w'].value() == pytest.approx(box[2]), '宽 / 高 show an ellipse\'s diameters'
        assert card.tags[0].kind == 'ellipse'
        card.kind_tiles['polygon'].click()
        polygon = _item(card)['paths'][0]
        assert polygon['type'] == 'star' and polygon['polygon'] and card.kind_tiles['polygon'].isChecked()
        assert not card.spins['inner'].parentWidget().isVisibleTo(card.card), 'a polygon has no inner corners'
        card.kind_tiles['star'].click()
        assert not _item(card)['paths'][0]['polygon'] and card.spins['inner'].parentWidget().isVisibleTo(card.card)
        card.kind_tiles['path'].click()
        assert _item(card)['paths'][0]['type'] == 'path' and card.path_row.isVisibleTo(card.card)
        assert not card.convert_button.isVisibleTo(card.card)
        undo = page.undo_stack.count()
        card.reverse_button.click()
        assert page.undo_stack.count() == undo+1
        # 样式 and 动画 pages: the stack is as tall as the page shown
        heights = []
        for index in range(3):
            card.tabs[index].click()
            QApplication.processEvents()
            assert card.pages.currentIndex() == index
            heights.append(card.pages.sizeHint().height())
            _shots(card, ('shape-path', 'style', 'motion')[index] + '-page')
        assert len(set(heights)) > 1


def _pull(widget, start, way, steps=6):
    """A drag with the left button from ``start`` by ``way`` (both widget pixels)."""
    QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=start.toPoint())
    for step in range(1, steps+1):
        QTest.mouseMove(widget, (start+way*step/steps).toPoint())
        QApplication.processEvents()
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=(start+way).toPoint())
    QApplication.processEvents()


def _spots(card):
    return {(name, handle): point for name, handle, point in card.diagram._spots()}


def test_the_drawing_is_dragged_by_its_handles_and_numbers(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        was, count = _item(card)['paths'][0], page.undo_stack.count()
        _pull(card.diagram, _spots(card)['box', (1, 0)], QPointF(-30, 0))
        now = _item(card)['paths'][0]
        assert now['w'] < was['w'] and now['h'] == was['h'] and (now['cx'], now['cy']) == (was['cx'], was['cy']), 'about its centre'
        assert page.undo_stack.count() == count+1 and card.spins['w'].value() == pytest.approx(now['w'], abs=.06)
        corner = next(point for (name, _handle), point in _spots(card).items() if name == 'radius')
        _pull(card.diagram, corner, QPointF(15, 15))
        assert _item(card)['paths'][0]['r'] > 0 and page.undo_stack.count() == count+2
        # a number on the drawing is dragged sideways; it stays inside its box at any length
        box = card.spins['w'].lineEdit()
        _pull(box, QPointF(6, 8), QPointF(60, 0))
        assert _item(card)['paths'][0]['w'] > now['w'] and page.undo_stack.count() == count+3
        _type_into(card.spins['w'], 1234.5)
        card.refresh()
        for pill in card.diagram.pills.values():
            if pill.isVisible():
                assert all(pill.rect().contains(spin.geometry()) for spin in pill.spins), pill.label
        # a star has its two radii on the drawing; no shape but a box has the link button
        card.kind_tiles['star'].click()
        assert not card.link_button.isVisibleTo(card.card)
        was = _item(card)['paths'][0]
        _pull(card.diagram, next(point for (name, _h), point in _spots(card).items() if name == 'outer'), QPointF(0, 20))
        assert _item(card)['paths'][0]['outer'] < was['outer']
        # a pen path: a point picked on the drawing is the one chosen on the picture
        card.kind_tiles['path'].click()
        points = [point for name, _handle, point in card.diagram._spots()]
        QTest.mouseClick(card.diagram, Qt.MouseButton.LeftButton, pos=points[2].toPoint())
        assert card.editor.selected_vertex() == (0, 2) and card.first_button.isEnabled()


def test_the_tracks_move_the_playhead_and_their_keys(tmp_path, monkeypatch):
    from twobyteasr.studio.shape_key_tracks import ROW
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        card.tabs[2].click()
        QApplication.processEvents()
        page.timeline.set_playhead(500)
        card.refresh()
        card.anim_tiles['draw_on'].click()
        tracks = card.tracks
        index = next(index for index, row in enumerate(tracks.rows) if row.name == 'trim.end')
        y, times = index*ROW+ROW//2, list(tracks.rows[index].times)
        assert times == [500, 1700] and [row.name for row in tracks.rows][:2] == ['trim.start', 'trim.end']
        x = round((tracks.x_of(500)+tracks.x_of(1700))/2)
        QTest.mouseClick(tracks, Qt.MouseButton.LeftButton, pos=QPoint(x, y))
        assert page.timeline.playhead_ms == pytest.approx(tracks.ms_at(x), abs=40)
        count = page.undo_stack.count()
        _pull(tracks, QPointF(tracks.x_of(1700), y), QPointF(40, 0))
        rows = _item(card)['keys']['trim.end']
        assert rows[0][0] == 500 and rows[1][0] > 1700 and rows[1][1] == 1. and page.undo_stack.count() == count+1
        assert 'anims' not in _item(card) or not _item(card)['anims'], 'a key moved by hand ends the one-click animation'
        # a path has a row while it has keys; its diamond takes the key off again
        card.tabs[0].click()
        card.kind_tiles['path'].click()
        card.path_key.click()
        card.tabs[2].click()
        path = next(row for row in tracks.all() if row.name == ('path', 0))
        assert path.state == 'on' and len(path.times) == 1
        card._track_toggled(('path', 0))
        assert 'keys' not in _item(card)['paths'][0] and all(row.name != ('path', 0) for row in tracks.all())


def test_tags_fill_their_row_and_an_empty_layer_has_only_the_plus(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        for _number in range(5):
            card.add_item('ellipse')
        QApplication.processEvents()
        lines = {}
        for chip in (*[chip for chip in card.tags if chip.isVisible()], card.add_button):
            lines.setdefault(chip.y(), []).append(chip)
        assert len(lines) > 1, 'six shapes do not fit in one line'
        for line in lines.values():
            assert max(chip.geometry().right() for chip in line) >= card.tag_row.width()-3, 'no empty end of a line'
        for _number in range(6):
            card._remove_item()
        assert not card.stored_layer()['doc']['items'] and card.add_button.isVisible()
        assert not card.pages.isVisible() and not card.track.isVisible()


def test_nothing_stands_on_a_second_surface(tmp_path, monkeypatch):
    """What the user saw on 2026-12-11: the window's sheet gave the pages a ground of their own, a box in the card."""
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        QApplication.processEvents()
        picture = card.card.grab().toImage()
        scale = picture.devicePixelRatio()
        between = card.strip.mapTo(card.card, QPoint(20, card.strip.height()+3))         # between two rows of the page
        outside = card.track.mapTo(card.card, QPoint(20, card.track.height()+4))         # between the tabs and the page
        assert picture.pixelColor(between*scale) == picture.pixelColor(outside*scale)


def test_tags_add_choose_reorder_delete(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        card.add_item('ellipse')
        card.add_item('star')
        shown = [chip for chip in card.tags if chip.isVisible()]
        assert [chip.text() for chip in shown] == ['矩形 1', '椭圆 2', '多角星 3'] and card.item_index == 2
        assert [chip.kind for chip in shown] == ['rect', 'ellipse', 'star'] and shown[2].isChecked()
        QTest.mouseClick(shown[0], Qt.MouseButton.LeftButton)
        assert card.item_index == 0 and shown[0].isChecked() and not shown[2].isChecked()
        assert card.kind_tiles['rect'].isChecked()
        card._move_item(1)
        assert [entry['name'] for entry in card.stored_layer()['doc']['items']] == ['椭圆 2', '矩形 1', '多角星 3']
        assert card.item_index == 1 and card.tags[1].isChecked()
        card._remove_item()
        assert [chip.text() for chip in card.tags if chip.isVisible()] == ['椭圆 2', '多角星 3']
        page.undo_stack.undo()
        assert [chip.text() for chip in card.tags if chip.isVisible()] == ['椭圆 2', '矩形 1', '多角星 3']


def test_diamonds_have_three_states_and_follow_the_playhead(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        card.tabs[2].click()
        trim_end = card.diamonds['trim.end']
        assert all(key.state == 'none' for key in trim_end) and card.tabs[2].text() == '动画' and card.tabs[2].count == 0
        trim_end[0].click()                                   # a key at 0 ms
        assert _item(card)['keys']['trim.end'] == [[0, 1., 'linear']]
        assert all(key.state == 'on' and key.text() == '◆' for key in trim_end) and card.tabs[2].count == 1
        assert all(field.state == 'on' for field in card.number_fields['trim.end']), 'the field edge shows the key too'
        page.timeline.set_playhead(2000)
        card.refresh()
        assert all(key.state == 'anim' and key.text() == '◇' for key in trim_end), 'keyed, none at this playhead'
        assert card.diamonds['trim.start'][0].state == 'none'
        _type_into(card.fields['trim.end'][0], 40.)            # a keyed value is written as a key here
        assert [row[:2] for row in _item(card)['keys']['trim.end']] == [[0, 1.], [2000, pytest.approx(.4)]]
        assert all(key.state == 'on' for key in trim_end)
        # stroke width shows on 样式 and on 动画: both boxes and both diamonds are one value
        width_boxes = card.fields['stroke.width']
        assert len(width_boxes) == 2 and len(card.diamonds['stroke.width']) == 1, '样式 has one diamond per row (below)'
        _type_into(width_boxes[1], 9.)
        assert _item(card)['stroke']['width'] == pytest.approx(9.) and width_boxes[0].value() == pytest.approx(9.)
        card.diamonds['stroke.width'][0].click()
        assert all(key.state == 'on' for key in card.diamonds['stroke.width'])
        assert card.row_keys['stroke'].state == 'on' and card.row_keys['fill'].state == 'none'
        card.row_keys['stroke'].click()                       # the row's diamond: a key here on width → width and opacity lose theirs
        assert 'stroke.width' not in _item(card)['keys'] and card.row_keys['stroke'].state == 'none'
        card.row_keys['stroke'].click()                       # none here: both get one
        assert all(name in _item(card)['keys'] for name in ('stroke.width', 'stroke.opacity'))
        assert card.row_keys['stroke'].state == 'on'
        trim_end[0].click()                                   # removes the key at 2000 ms
        assert [row[0] for row in _item(card)['keys']['trim.end']] == [0]
        # the ease of the keys at the playhead
        card.ease.setCurrentIndex(card.ease.findData('ease-out'))
        card.ease.activated.emit(card.ease.currentIndex())
        assert _item(card)['keys']['stroke.width'][0][2] == 'ease-out'


def test_leaving_a_box_unchanged_writes_no_key(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        card.tabs[2].click()
        width = card.fields['stroke.width'][1]
        _type_into(width, 4.)
        card.diamonds['stroke.width'][0].click()
        page.timeline.set_playhead(3000)
        card.refresh()
        _type_into(width, 11.)
        page.timeline.set_playhead(1000)                      # 6.333…, the box shows it rounded
        card.refresh()
        before, count = _item(card)['keys']['stroke.width'], page.undo_stack.count()
        assert [row[0] for row in before] == [0, 3000]
        width.setFocus()
        width.editingFinished.emit()
        QApplication.processEvents()
        assert _item(card)['keys']['stroke.width'] == before and page.undo_stack.count() == count


def test_stroke_popover_writes_every_part_with_one_undo_step_each(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        card.tabs[1].click()
        QTest.mouseClick(card.stroke_color, Qt.MouseButton.LeftButton)
        popover = card.popovers['stroke']
        assert popover.isVisible()
        _shots(card, 'style-page-popover')
        if os.environ.get('TWOBYTEASR_SHAPE_CARD_SHOTS'):
            popover.grab().save(str(Path(os.environ['TWOBYTEASR_SHAPE_CARD_SHOTS'])/'stroke-popover.png'))
        count = page.undo_stack.count()
        popover.colours[3].click()                            # a palette colour turns the stroke on
        item = _item(card)
        assert item['stroke']['color'] == '#e8503c' and item['stroke']['on'] and page.undo_stack.count() == count+1
        assert popover.colours[3].lit and card.stroke_color.colour == '#e8503c'
        # the width slider: a preview while dragged, one undo step when let go
        slider = popover.fields['stroke.width'].slider
        count = page.undo_stack.count()
        slider.setSliderDown(True)
        for value in (10, 14, 18):
            slider.setValue(value)
        assert page._video_effects_preview_overrides and page.undo_stack.count() == count
        assert all(spin.value() == pytest.approx(18.) for spin in card.fields['stroke.width'])
        slider.setSliderDown(False)
        assert _item(card)['stroke']['width'] == pytest.approx(18.) and page.undo_stack.count() == count+1
        assert not page._video_effects_preview_overrides
        popover.line_type.buttons['dash'].click()
        dash = _item(card)['stroke']['dash']
        assert len(dash) == 2 and dash[0] > 1 and popover.line_type.buttons['dash'].isChecked()
        popover.line_type.buttons['dot'].click()
        stroke = _item(card)['stroke']
        assert stroke['dash'][0] <= 1. and stroke['cap'] == 'round' and popover.cap.buttons['round'].isChecked()
        _type_into(popover.dash_on, 12.)
        _type_into(popover.dash_off, 8.)
        assert _item(card)['stroke']['dash'] == [12., 8.]
        popover.line_type.buttons['solid'].click()
        assert _item(card)['stroke']['dash'] == []
        popover.cap.buttons['square'].click()
        popover.join.buttons['bevel'].click()
        assert (_item(card)['stroke']['cap'], _item(card)['stroke']['join']) == ('square', 'bevel')
        assert not popover.miter_field.isEnabled(), 'the miter limit only matters for 尖角'
        popover.join.buttons['miter'].click()
        assert popover.miter_field.isEnabled()
        _type_into(popover.miter, 7.)
        assert _item(card)['stroke']['miter'] == pytest.approx(7.)
        card.keys['stroke.dash_offset'].click()               # the popover's offset field has no diamond (draft); its edge shows the key
        assert [row[0] for row in _item(card)['keys']['stroke.dash_offset']] == [0]
        assert popover.fields['stroke.dash_offset'].state == 'on'
        popover.on.click()
        assert not _item(card)['stroke']['on'] and not card.stroke_on.isChecked()
        popover.hide()


def test_fill_popover_and_the_style_rows(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        card.tabs[1].click()
        filled = _item(card)['fill']['on']
        card.fill_on.click()
        assert _item(card)['fill']['on'] is (not filled) and card.fill_color.lit is (not filled)
        popover = card.open_popover('fill')
        popover.rule.buttons['evenodd'].click()
        assert _item(card)['fill']['rule'] == 'evenodd'
        slider = popover.fields['fill.opacity'].slider
        count = page.undo_stack.count()
        QTest.mouseClick(slider, Qt.MouseButton.LeftButton, pos=QPoint(slider.width()//2, slider.height()//2))
        assert _item(card)['fill']['opacity'] == pytest.approx(.5, abs=.03) and page.undo_stack.count() == count+1
        assert card.fields['fill.opacity'][0].value() == pytest.approx(50., abs=3)
        popover.hide()


def test_path_key_diamond_adds_and_removes_the_key_at_the_playhead(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch) as (page, card):
        rows = [[100., 60., 100., 60., 100., 60.], [300., 60., 300., 60., 300., 60.], [200., 200., 200., 200., 200., 200.]]
        assert card.add_path(dict(closed=True, pts=rows), '测试路径') == 0
        card.refresh()
        assert card.path_key.state == 'none' and card.path_row.isVisibleTo(card.card)
        card.path_key.click()
        assert [row[0] for row in _item(card)['paths'][0]['keys']] == [0] and card.path_key.state == 'on'
        page.timeline.set_playhead(1500)
        card.refresh()
        assert card.path_key.state == 'anim'
        card.path_key.click()
        assert [row[0] for row in _item(card)['paths'][0]['keys']] == [0, 1500]
        card.path_key.click()                                 # the key here goes; the one at 0 stays
        assert [row[0] for row in _item(card)['paths'][0]['keys']] == [0]
        page.timeline.set_playhead(0)
        card.refresh()
        card.path_key.click()                                 # the last key: no keys, the shape kept
        source = _item(card)['paths'][0]
        assert 'keys' not in source and len(source['pts']) == 3 and card.path_key.state == 'none'
        assert cs.sample_path(source, 0)['pts'][1][:2] == pytest.approx([300., 60.])


def test_window_shortcuts_leave_the_shape_tools_their_keys(tmp_path, monkeypatch):
    """Real-window audit 2026-12-10: P picked 钢笔 and also turned the object mask tool on, because the
    page runs its shortcuts from the native key message before Qt asks the picture."""
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        scene = page.video_compositor
        page.activateWindow()
        # The page prepares its find panel in slices after it opens, and the last slice gives the find
        # field the keyboard (2026-12-11: this test then failed now and then); let it finish first.
        deadline = time.monotonic()+15
        while getattr(page, '_preparing_find_dialog', None) is not None and time.monotonic() < deadline:
            QTest.qWait(20)
        QApplication.processEvents()
        card.tags[0].click()                                  # 选择 on, the keyboard to the picture
        QApplication.processEvents()
        assert card.editor.tool == 'select' and QApplication.focusWidget() is scene
        steps = page.undo_stack.count()
        for key in ('P', 'M', 'L', 'V', 'Shift+C', 'Esc'):
            assert page._dispatch_shortcut_key(key, timestamp=1, native=True) is False, key
        assert not page.object_mask_button.isChecked() and page.undo_stack.count() == steps, 'no 对象蒙版, no 标记'
        QTest.keyClick(scene, Qt.Key.Key_P)
        assert card.editor.tool == 'pen' and not page.object_mask_button.isChecked()
        card.tags[0].setFocus()                               # the picture without the keyboard: the window's keys as before
        QApplication.processEvents()
        from twobyteasr.studio.picture_editor_keys import picture_editor_owns
        assert not picture_editor_owns(page, 'P')
        scene.setFocus()
        QApplication.processEvents()
        assert picture_editor_owns(page, 'P') and not picture_editor_owns(page, 'Ctrl+P') and not picture_editor_owns(page, 'K')
        QTest.keyClick(scene, Qt.Key.Key_Escape)
        QTest.keyClick(scene, Qt.Key.Key_Escape)
        assert card.editor.tool == 'layer' and not picture_editor_owns(page, 'P'), '图层: P is the window\'s again'


# ---------------------------------------------------------------- step 2 (2026-12-11): looks and one-click animations
def test_looks_are_one_step_each_stay_lit_after_tuning_and_neon_glows(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        card.tabs[1].click()
        assert [tile.text() for tile in card.look_tiles.values()] == ['实心', '线框', '虚线框', '标签', '粗白线', '霓虹', '半透明', '强调']
        assert [kind for kind, tile in card.look_tiles.items() if tile.lit] == ['accent'], 'a new rectangle is 强调 red'
        count = page.undo_stack.count()
        card.look_tiles['outline'].click()
        item = _item(card)
        assert not item['fill']['on'] and item['stroke']['on'] and item['stroke']['color'] == '#ffd25a'
        assert page.undo_stack.count() == count+1
        assert [kind for kind, tile in card.look_tiles.items() if tile.lit] == ['outline']
        _type_into(card.fields['stroke.width'][0], 6.)            # the draft's flow: 线框, then 粗细 6
        assert _item(card)['stroke']['width'] == pytest.approx(6.) and card.look_tiles['outline'].lit
        card.look_tiles['tag'].click()
        assert _item(card)['paths'][0]['r'] == pytest.approx(min(_item(card)['paths'][0]['w'], _item(card)['paths'][0]['h'])/2)
        card.look_tiles['neon'].click()
        assert _item(card)['stroke']['glow'] == pytest.approx(14.) and card.look_tiles['neon'].lit
        _shots(card, 'style-looks')
        popover = card.open_popover('stroke')
        QApplication.processEvents()
        assert popover.glow.value() == pytest.approx(14.)
        _type_into(popover.glow, 0.)
        assert _item(card)['stroke']['glow'] == 0 and not card.look_tiles['neon'].lit, '光晕 0: no longer 霓虹'
        popover.hide()
        page.undo_stack.undo()
        assert _item(card)['stroke']['glow'] == pytest.approx(14.)


def test_one_click_animations_from_the_playhead_their_row_and_keys_by_hand(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        card.tabs[2].click()
        assert [tile.text() for tile in card.anim_tiles.values()] == ['描边画出', '由中间展开', '虚线流动', '淡入', '变成另一形状', '闪一下']
        assert not card.anim_box.isVisibleTo(card.card) and card.tracks.isVisibleTo(card.card), 'the tracks are always there'
        page.timeline.set_playhead(1000)
        card.refresh()
        start = card.source_ms()
        count = page.undo_stack.count()
        card.anim_tiles['draw_on'].click()
        item = _item(card)
        assert item['anims'] == [dict(kind='draw_on', start=start, end=start+1200, curve='ease-out')]
        assert item['keys']['trim.end'] == [[start, 0., 'ease-out'], [start+1200, 1., 'linear']]
        assert page.undo_stack.count() == count+1 and card.anim_tiles['draw_on'].lit
        row = card.anim_rows['draw_on']
        assert row.isVisibleTo(card.card) and (row.start.text(), row.end.text()) == ('0:01.0', '0:02.2')
        assert row.ease.currentData() == 'ease-out' and card.tabs[2].count == 1
        _shots(card, 'motion-applied')
        row.ease.setCurrentIndex(row.ease.findData('linear'))
        row.ease.activated.emit(row.ease.currentIndex())
        assert _item(card)['anims'][0]['curve'] == 'linear' and _item(card)['keys']['trim.end'][0][2] == 'linear'
        page.timeline.set_playhead(3000)
        card.refresh()
        row.end.click()                                         # ends at the playhead
        assert _item(card)['anims'][0]['end'] == card.source_ms() and row.end.text() == '0:03.0'
        page.timeline.set_playhead(500)
        card.refresh()
        row.end.click()                                         # before its start: said on the card, nothing written
        assert _item(card)['anims'][0]['end'] == start+2000 and card.hint.isVisible() and '0.1' in card.hint.text()
        # A key added by hand: ordinary keys from now on, the row goes
        page.timeline.set_playhead(2000)
        card.refresh()
        card.keys['trim.end'].click()
        item = _item(card)
        assert item['anims'] == [] and len(item['keys']['trim.end']) == 3
        assert 'draw_on' not in card.anim_rows and not card.anim_tiles['draw_on'].lit
        page.undo_stack.undo()
        assert _item(card)['anims'] and card.anim_rows['draw_on'].isVisibleTo(card.card)
        # The lit tile again (or ✕): taken off, the trim back to whole
        card.anim_tiles['draw_on'].click()
        item = _item(card)
        assert item['anims'] == [] and 'trim.end' not in item['keys'] and item['trim']['end'] == 1
        card.anim_tiles['fade_in'].click()
        card.anim_tiles['blink'].click()
        assert [anim['kind'] for anim in _item(card)['anims']] == ['blink'], 'the same values: 闪一下 replaces 淡入'
        card.anim_rows['blink'].close.click()
        assert _item(card)['anims'] == [] and not _item(card)['keys']


def test_morph_goes_to_its_end_key_with_the_points_showing(tmp_path, monkeypatch):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        card.tabs[2].click()
        page.timeline.set_playhead(500)
        card.refresh()
        start = card.source_ms()
        card.anim_tiles['morph'].click()
        QApplication.processEvents()
        (source,) = _item(card)['paths']
        assert source['type'] == 'path' and [row[0] for row in source['keys']] == [start, start+1000]
        assert card.source_ms() == start+1000 and card.editor.tool == 'select'
        assert card.hint.isVisible() and '结束' in card.hint.text()
        assert card.anim_rows['morph'].isVisibleTo(card.card)
        card.tabs[0].click()
        assert not card.hint.isVisible(), 'another page: the notice is done'


# ---------------------------------------------------------------- M4 (2026-12-11): 路径效果, 合成一个 / 拆开, gradients

def _ops(card):
    return _item(card).get('ops') or []


def _add(card, kind):
    """By its picture, as a user; one more of a kind that is there is in the picture's menu."""
    if card.effects.of_kind(kind):
        card.effects.add(kind)
    else:
        card.effects.tiles[kind].click()
    QApplication.processEvents()
    return _ops(card)[-1]


def _row(card, index=-1):
    return card.effects.rows[card.effects.order[index]]


@pytest.fixture
def kernel():
    from twobyteasr.studio.shape_operator_widgets import kernel
    found = kernel()
    if found is None:
        pytest.skip('this kernel has no path operators')
    return found


def test_path_effects_are_pictures_and_take_one_row_each(tmp_path, monkeypatch, kernel):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        tiles = card.effects.tiles
        assert 'ops' not in _item(card) and not card.effects.rows and not any(tile.lit for tile in tiles.values())
        assert [kind for kind, tile in tiles.items() if tile.isEnabled()] == [kind for kind in tiles if kind != 'merge'], \
            '合并路径 needs two paths'
        count = page.undo_stack.count()
        op = _add(card, 'repeater')
        assert op['type'] == 'repeater' and op['copies'] == 3 and page.undo_stack.count() == count+1
        row = _row(card)
        assert row.isVisibleTo(card.card) and row.details.isHidden() and tiles['repeater'].lit
        # a dragged number is seen at once and is one step when it is let go
        field, _scale = row.fields['copies']
        field.spin.setValue(5)
        assert card.item()['ops'][0]['copies'] == 5 and _ops(card)[0]['copies'] == 3 and page.undo_stack.count() == count+1
        field.spin.editingFinished.emit()
        assert _ops(card)[0]['copies'] == 5 and page.undo_stack.count() == count+2
        field.spin.editingFinished.emit()
        assert page.undo_stack.count() == count+2, 'a box that was only looked at writes nothing'
        # the rest is behind ⌄
        closed = row.sizeHint().height()
        row.more.click()
        assert not row.details.isHidden() and row.sizeHint().height() > closed
        _type_into(row.fields['scale_x'][0].spin, 80.)
        row.choice.buttons[True].click()
        assert _ops(card)[0]['scale_x'] == pytest.approx(.8) and _ops(card)[0]['above'] is True
        _shots(card, 'effect-repeater-open')
        row.close_button.click()
        assert 'ops' not in _item(card) and not card.effects.rows
        page.undo_stack.undo()
        assert _ops(card)[0]['above'] is True and not _row(card).details.isHidden(), 'back as it was, still open'


def test_every_effect_has_a_working_row(tmp_path, monkeypatch, kernel):
    from twobyteasr.studio import shape_operator_widgets as sw
    from twobyteasr.timeline import shape_operators as so
    for kind in so.TYPES[:-1]:
        shown = {name for name, *_rest in (sw.MAIN[kind], *sw.REST.get(kind, ()))}
        assert shown == set(so.NUMBERS[kind]), f'{kind}: every number has its box'
        for name, _label, low, high, _decimals, _unit, scale, _tip in (sw.MAIN[kind], *sw.REST.get(kind, ())):
            _default, least, most = so.NUMBERS[kind][name]
            assert least <= low/scale and high/scale <= most, f'{kind}.{name}: a box offers nothing the document refuses'
    with shape_page(tmp_path, monkeypatch, shape='star') as (page, card):
        for kind in so.TYPES[:-1]:
            _add(card, kind)
        assert [op['type'] for op in _ops(card)] == list(so.TYPES[:-1])
        for op_id, row in card.effects.rows.items():
            row.open(True)
            for name, (field, scale) in row.fields.items():
                value = field.spin.value()+1
                _type_into(field.spin, value)
                op = next(op for op in _ops(card) if op['id'] == op_id)
                assert op[name]*scale == pytest.approx(min(value, field.spin.maximum())), (row.kind, name)
            # the slider is the main value's, whatever else the row holds
            before, main = next(op for op in _ops(card) if op['id'] == op_id), sw.MAIN[row.kind][0]
            # Aim away from the current value: the expanded set of effects can
            # put the knob precisely at the old, fixed destination on some DPIs.
            left = row.slider.value() > (row.slider.minimum()+row.slider.maximum())/2
            count, middle = page.undo_stack.count(), QPointF(row.slider.width()*.5, row.slider.height()/2)
            _pull(row.slider, middle, QPointF(row.slider.width()*(-.35 if left else .35), 0))
            after = next(op for op in _ops(card) if op['id'] == op_id)
            assert {name for name in row.fields if after[name] != before[name]} == {main} and page.undo_stack.count() == count+1
        assert kernel.render_shapes(cs.frame_json(card.stored_layer(), 0), 96, 54)
        _shots(card, 'effect-all-open')


def test_effect_keys_follow_the_playhead_and_count_as_animation(tmp_path, monkeypatch, kernel):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        _add(card, 'twist')
        row = _row(card)
        page.timeline.playhead_ms = 1000
        card.refresh()
        row.keys['angle'].click()
        assert row.keys['angle'].state == 'on' and len(_ops(card)[0]['keys']['angle']) == 1
        page.timeline.playhead_ms = 2000
        card.refresh()
        assert row.keys['angle'].state == 'anim'
        _type_into(row.fields['angle'][0].spin, 200.)
        rows = _ops(card)[0]['keys']['angle']
        assert len(rows) == 2 and rows[1][1] == 200.
        assert card.tabs[2].count == 1, 'the 动画 tab counts it'
        # the ease of the key here is set on the 动画 page, as for the other values
        assert card.ease.isEnabled()
        card.ease.setCurrentIndex(card.ease.findData('hold'))
        card.ease.activated.emit(card.ease.currentIndex())
        assert _ops(card)[0]['keys']['angle'][1][2] == 'hold'
        page.timeline.playhead_ms = 1500
        card.refresh()
        assert row.fields['angle'][0].spin.value() == pytest.approx((rows[0][1]+200.)/2, abs=1)
        for at in (1000, 2000):
            page.timeline.playhead_ms = at
            card.refresh()
            row.keys['angle'].click()
        assert 'keys' not in _ops(card)[0] and _ops(card)[0]['angle'] == 200.


def test_effects_change_places_by_drag_and_by_menu_and_can_be_switched_off(tmp_path, monkeypatch, kernel):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        for kind in ('round', 'zigzag', 'twist'):
            _add(card, kind)
        QApplication.processEvents()
        count = page.undo_stack.count()
        row, last = _row(card, 0), _row(card, 2)
        grip = row.grip
        start = QPoint(5, 10)
        QTest.mousePress(grip, Qt.LeftButton, pos=start)
        QTest.mouseMove(grip, start+QPoint(0, 12))
        QTest.mouseMove(grip, grip.mapFromGlobal(last.mapToGlobal(QPoint(5, last.height()-2))))
        assert card.effects.mark.isVisibleTo(card.card)
        _shots(card, 'effect-drag')
        QTest.mouseRelease(grip, Qt.LeftButton, pos=start)
        assert [op['type'] for op in _ops(card)] == ['zigzag', 'twist', 'round'] and page.undo_stack.count() == count+1
        assert not card.effects.mark.isVisibleTo(card.card)
        card.effects.move(_ops(card)[2]['id'], 0)
        assert [op['type'] for op in _ops(card)] == ['round', 'zigzag', 'twist']
        assert [card.effects.rows[op_id].kind for op_id in card.effects.order] == ['round', 'zigzag', 'twist']
        before = bytes(kernel.render_shapes(cs.frame_json(card.stored_layer(), 0), 96, 54))
        card.effects.switch(_ops(card)[1]['id'])
        assert _ops(card)[1]['on'] is False and not _row(card, 1).grip.lit
        assert bytes(kernel.render_shapes(cs.frame_json(card.stored_layer(), 0), 96, 54)) != before


def test_shapes_picked_with_ctrl_become_one_and_come_apart_again(tmp_path, monkeypatch, kernel):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        card.add_item('ellipse')
        card.add_item('star')
        original = card.stored_layer()
        assert not card.combine_button.isVisibleTo(card.card) and not card.split_button.isVisibleTo(card.card)
        card.tags[0].click()
        QTest.mouseClick(card.tags[1], Qt.LeftButton, Qt.ControlModifier)
        assert card.combine_button.isVisibleTo(card.card) and card.tags[0].isChecked() and card.tags[1].isChecked()
        assert not card.tags[2].isChecked()
        _shots(card, 'combine-picked')
        QTest.mouseClick(card.tags[1], Qt.LeftButton, Qt.ControlModifier)
        assert not card.combine_button.isVisibleTo(card.card), 'a second Ctrl click lets it go'
        QTest.mouseClick(card.tags[1], Qt.LeftButton, Qt.ControlModifier)
        count = page.undo_stack.count()
        card.combine_button.click()
        items = card.stored_layer()['doc']['items']
        assert page.undo_stack.count() == count+1 and len(items) == 2 and card.item_index == 0
        assert [op['type'] for op in items[0]['ops']] == ['merge'] and len(items[0]['paths']) == 2
        assert card.split_button.isVisibleTo(card.card) and not card.combine_button.isVisibleTo(card.card)
        row = _row(card)
        row.modes.buttons['subtract'].click()
        assert _ops(card)[0]['mode'] == 'subtract'
        _shots(card, 'combined')
        card.split_button.click()
        apart = card.stored_layer()['doc']['items']
        assert [item['paths'] for item in apart] == [item['paths'] for item in original['doc']['items']]
        for _step in range(3):
            page.undo_stack.undo()
        assert card.stored_layer() == original


def test_a_fill_becomes_a_gradient_and_one_colour_again(tmp_path, monkeypatch, kernel):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        plain = _item(card)['fill']
        popover = card.open_popover('fill')
        QApplication.processEvents()
        assert not popover.bar.isVisible() and not popover.gradient_row.isVisible(), 'as before while it is one colour'
        low = popover.height()
        count = page.undo_stack.count()
        popover.ink.buttons['linear'].click()
        QApplication.processEvents()
        gradient = _item(card)['fill']['gradient']
        assert page.undo_stack.count() == count+1 and gradient['type'] == 'linear' and len(gradient['stops']) == 2
        assert gradient['stops'][0][1] == plain['color'] and popover.bar.isVisible() and popover.height() > low
        assert card.fill_color.gradient == gradient
        # a click on the bar: one more colour; the palette gives it its colour
        QTest.mouseClick(popover.bar, Qt.LeftButton, pos=QPoint(popover.bar.width()//2, 8))
        assert len(_item(card)['fill']['gradient']['stops']) == 3 and popover.bar.index == 1
        next(chip for chip in popover.colours if chip.colour == '#e8503c').click()
        stops = _item(card)['fill']['gradient']['stops']
        assert stops[1][1] == '#e8503c' and stops[0][1] == _item(card)['fill']['color'], 'the plain colour stays the first one'
        _type_into(popover.stop_opacity, 40)
        assert _item(card)['fill']['gradient']['stops'][1][2] == pytest.approx(.4)
        _type_into(popover.angle, 180)
        assert _item(card)['fill']['gradient']['angle'] == 180
        folder = os.environ.get('TWOBYTEASR_SHAPE_CARD_SHOTS')
        if folder:
            popover.grab().save(str(Path(folder)/'gradient-popover.png'))
        popover.ink.buttons['radial'].click()
        assert _item(card)['fill']['gradient']['type'] == 'radial' and not popover.angle_field.isVisible()
        assert not any(tile.lit for tile in card.look_tiles.values()), 'no look is lit on a gradient'
        picture = bytes(kernel.render_shapes(cs.frame_json(card.stored_layer(), 0), 96, 54))
        assert len(set(picture[index:index+3] for index in range(0, len(picture), 4))) > 10
        popover.ink.buttons['solid'].click()
        assert 'gradient' not in _item(card)['fill'] and not popover.bar.isVisible() and popover.height() == low
        popover.ink.buttons['linear'].click()
        popover.hide()
        card.look_tiles['accent'].click()
        assert 'gradient' not in _item(card)['fill'] and card.look_tiles['accent'].lit


def test_a_locked_track_keeps_effects_and_tags_as_they_are(tmp_path, monkeypatch, kernel):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        card.add_item('ellipse')
        _add(card, 'round')
        row = _row(card)
        track, _clip = card.target()
        track.locked = True
        card.refresh()
        before, count = card.stored_layer(), page.undo_stack.count()
        assert not any(tile.isEnabled() for tile in card.effects.tiles.values()) and not row.isEnabled()
        assert not card.diagram.isEnabled()
        card.effects.add('twist')
        card.effects.remove(_ops(card)[0]['id'])
        card.picked = [item['id'] for item in before['doc']['items']]
        card._combine()
        card.set_gradient('fill', dict(type='linear', angle=0., stops=[[0., '#ffffff', 1.], [1., '#000000', 1.]]))
        assert card.stored_layer() == before and page.undo_stack.count() == count
        planted(page)


def test_more_copies_than_can_be_drawn_are_said_on_the_card(tmp_path, monkeypatch, kernel):
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        for _number in range(2):
            _add(card, 'repeater')
            _type_into(_row(card).fields['copies'][0].spin, 40.)
        assert '1600' in card.effects.note.text() and '1000' in card.effects.note.text()
        _type_into(_row(card).fields['copies'][0].spin, 4.)
        assert card.effects.note.text() == ''



def test_converted_letter_diagram_and_wave_controls(tmp_path, monkeypatch, kernel):
    from tests.test_text_layer_hooks import title
    from twobyteasr.timeline import content_text as ct
    from twobyteasr.timeline.text_to_shape import convert
    from twobyteasr.playback import text_fonts
    with shape_page(tmp_path, monkeypatch, shape='rect') as (page, card):
        made = title('题', 84., paint=dict(fill=dict(color='#ffffff'), strokes=[dict(width=2, color='#171717')]))
        frame = ct.frame_json(made, 0, text_fonts.registered_key, text_fonts.registered_fallback(made))
        layer, lost = convert(made, kernel.outline_text(frame))
        assert len(layer['doc']['items']) == 1 and not lost
        layer['doc']['size'] = card.stored_layer()['doc']['size']
        assert card.write_layer(layer, '转成形状图层')
        card.refresh()
        QTest.qWait(80)
        diagram = card.diagram
        assert len(diagram.others) >= 2 and diagram.isVisible()
        box = diagram.figure.boundingRect()
        assert box.width() > 50 and box.height() > 50
        assert diagram._bounds() == pytest.approx([box.center().x(), box.center().y(), box.width(), box.height()])
        _shots(card, 'compound-glyph')
        _add(card, 'wave')
        row = _row(card)
        row.open(True)
        row.options['waveform'].buttons['triangle'].click()
        row.options['direction'].buttons['path'].click()
        row.keys['phase'].click()
        wave = _ops(card)[0]
        assert wave['waveform'] == 'triangle' and wave['direction'] == 'path' and wave['keys']['phase']
        assert card.tabs[2].count == 1
        QTest.qWait(80)
        _shots(card, 'wave-controls')
        page.undo_stack.undo()
        assert not _ops(card)[0].get('keys')
