"""The 「画笔」 card and its exposure sheet (motion workbench M3)."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.paint_page import draw, kernel_or_skip, key, paint_page, pixels, settle, shot, strokes, wave
from twobyteasr.playback import paint_store as ps
from twobyteasr.studio import paint_sheet_model as sheets
from twobyteasr.studio.paint_brushes import PenSettings, import_brush
from twobyteasr.timeline import content_paint as cp


@pytest.fixture(autouse=True)
def kernel():
    kernel_or_skip()


def cells(card):
    return [(cell['drawing'], cell['frames']) for cell in card.stored_layer()['doc']['sheet']['cells']]


@pytest.mark.parametrize('custom', [False, True])
def test_expand_small_paint_keeps_strokes_and_history(tmp_path, monkeypatch, custom):
    import numpy as np
    from PySide6.QtGui import QImage, QPainter
    from twobyteasr.playback.video_compositor import layer_geometry
    from twobyteasr.projects.studio_project import VideoTransform

    def setup(clip):
        if custom:
            clip.transform = VideoTransform(scale_x=.82, scale_y=.74, position_x=.52, position_y=.48,
                                            rotation=11., anchor_x=.43, anchor_y=.54)

    def rendered(card):
        clip = card.target()[1]
        size = card.stored_layer()['doc']['size']
        buf = pixels(card, size=size)
        canvas = QImage(*SIZE, QImage.Format_ARGB32)
        canvas.fill(Qt.transparent)
        local, matrix = layer_geometry(*SIZE, dict(transform=clip.transform, effects=clip.effects), *size)
        with QPainter(canvas) as painter:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.setTransform(matrix)
            painter.drawImage(local, QImage(buf.data, *size, size[0]*4, QImage.Format_ARGB32))
        return np.frombuffer(canvas.constBits(), np.uint8).reshape(SIZE[1], SIZE[0], 4)[..., 3].copy()
    from tests.layer_parity import SIZE
    with paint_page(tmp_path, monkeypatch, size=(160, 160), change=setup) as (page, card):
        draw(page, card, [(20, 40), (50, 65), (80, 90)])
        settle()
        before, old_asset = card.stored_layer(), card.target()[1].asset_id
        assert strokes(card) and card.expand_canvas.isVisibleTo(card.card)
        initial = rendered(card)
        points = strokes(card)[0]['samples']
        shot(card.card, 'expand-before')
        card.expand_canvas.click()
        settle()
        asset = next(a for a in page.project.media_pool if a.asset_id == card.target()[1].asset_id)
        assert asset.asset_id != old_asset and not card.expand_canvas.isVisibleTo(card.card)
        assert (asset.video_metadata['width'], asset.video_metadata['height']) == SIZE
        assert strokes(card)[0]['samples'] == [[x+160*64, y+55*64, *rest] for x, y, *rest in points]
        def centre(alpha):
            return np.average(np.argwhere(alpha), axis=0, weights=alpha[alpha > 0])
        final = rendered(card)
        assert np.max(np.abs(centre(initial) - centre(final))) < .05
        assert np.abs(initial.astype(int) - final).mean() < .02
        assert pixels(card)[:, :, 3].max() > 0
        shot(card.card, 'expand-after')
        page.undo_stack.undo()
        settle()
        assert card.target()[1].asset_id == old_asset and card.stored_layer() == before
        assert np.array_equal(initial, rendered(card))
        page.undo_stack.redo()
        settle()
        assert card.target()[1].asset_id == asset.asset_id


def test_expand_every_drawing_rebases_clone_sources():
    layer = cp.new_layer(101, 103)
    layer, key = cp.with_media(layer, 'sample.mov')
    original = cp.clean_stroke(dict(tool='clone', source=dict(media=key), offset=[64, 0],
                                    samples=[[3200, 3200, 1024, 0, 0, 0, 0]]))
    layer = ps.set_strokes(layer, 'd1', [original])
    old = layer['doc']['drawings'][0]
    layer['doc']['drawings'].append(dict(old, id='d2'))
    for size in ((320, 180), (640, 360)):
        layer = ps.expanded_layer(layer, size)
        for drawing in layer['doc']['drawings']:
            stroke, = ps.get_strokes(drawing['strokes'])
            assert stroke['source']['fit_size'] == [101, 103]
            assert [v+d for v, d in zip(stroke['samples'][0], stroke['offset'])] == [3264, 3200]
    assert ps.get_strokes(old['strokes'])[0] == original


# ---------------------------------------------------------------- the pen
def test_the_pen_is_the_persons_and_is_kept():
    first = PenSettings()
    first.change(colour='#123456', smoothing='much', pressure=.4, onion=dict(on=False, before=2, after=0, opacity=.7))
    first.choose('pencil')
    first.set_size(33.)
    again = PenSettings()
    assert (again.brush, again.colour, again.smoothing, again.pressure, again.size()) == ('pencil', '#123456', 'much', .4, 33.)
    assert again.onion == dict(on=False, before=2, after=0, opacity=.7)
    assert again.size(eraser=True) != 33.                       # the eraser has a size of its own
    style = again.style(0.)
    assert style['tool'] == 'brush' and style['size'] == 33. and style['color'] == '#123456'
    assert again.style(0., eraser=True)['blend'] == 'erase'


def test_a_brush_file_is_taken_and_a_smudge_brush_is_refused_in_plain_words(tmp_path):
    import json
    source = next(path for path in ps._brushes_folder().rglob('*.myb'))
    pen, mine = PenSettings(), tmp_path / '我的笔.myb'
    mine.write_text(source.read_text(encoding='utf-8'), encoding='utf-8')
    assert import_brush(pen, str(mine)) == '我的笔'
    count = len(pen.brushes())
    assert pen.entry()['name'] == '我的笔' and count == len(PenSettings().brushes()) >= 16
    smudge = json.loads(source.read_text(encoding='utf-8'))
    smudge['settings']['smudge'] = dict(base_value=.8, inputs={})
    bad = tmp_path / 'smudge.myb'
    bad.write_text(json.dumps(smudge), encoding='utf-8')
    if not ps.can('smudge'):
        with pytest.raises(ValueError) as said:
            import_brush(pen, str(bad))
        assert '涂抹' in str(said.value) and '换一支' in str(said.value)
    bad.write_text('{', encoding='utf-8')
    with pytest.raises(ValueError):
        import_brush(pen, str(bad))
    assert len(pen.brushes()) == count


# ---------------------------------------------------------------- the pages
def test_the_pages_of_the_card(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        assert card.card.isVisibleTo(page) and len(card.tiles) == len(card.pen.brushes()) >= 15
        QTest.qWait(400)                                        # the tiles are drawn one by one
        assert all(tile.image is not None for tile in card.tiles.values())
        card.more_bar.setChecked(True)
        shot(card.card, 'card-pen-more')
        card.more_bar.setChecked(False)
        card.choose_brush('watercolor')
        assert card.tiles['watercolor'].lit and not card.tiles['pen'].lit
        draw(page, card)
        assert strokes(card)[0]['tool'] == 'brush' and strokes(card)[0]['size'] == 60
        card.tabs[1].click()
        assert card.pages.currentIndex() == 1 and not card.trim_row.isVisibleTo(card.card)
        shot(card.card, 'card-appear')
        card.editor.start('paint_select')
        card.editor.choose_all()
        assert card.trim_row.isVisibleTo(card.card) and '1' in card.scope.what
        shot(card.card, 'card-appear-chosen')
        card.tabs[2].click()
        assert not card.sheet_box.isVisibleTo(card.card)
        card.sheet_on.click()
        assert card.sheet_box.isVisibleTo(card.card) and card.frame_by_frame()
        shot(card.card, 'card-frames')


def holes(card):
    """Rows of the card that end before the card does, as (object names, gap)."""
    found = []
    rows = [card.sheet_box, *(layout.itemAt(index).widget() for page in (card.pages.currentWidget(), card.more)
                              for layout in (page.layout(),) for index in range(layout.count())), card.scope]
    for row in rows:
        if row is None or row is card.more or not row.isVisibleTo(card.card):
            continue
        parts = [part for part in row.children() if hasattr(part, 'geometry') and hasattr(part, 'isVisibleTo') and part.isVisibleTo(row)]
        right = max((part.geometry().right() for part in parts), default=row.width() - 1)
        if row.width() - 1 - right > 2 or abs(row.mapTo(card.card, row.rect().topRight()).x() - card.pages.mapTo(card.card, card.pages.rect().topRight()).x()) > 2:
            found.append(([part.objectName() or type(part).__name__ for part in parts], row.width() - 1 - right))
    return found


def cut(card):
    """Names of the fields and buttons whose top or bottom edge their row hides."""
    from twobyteasr.studio.shape_card_parts import FlatButton, KeyField
    parts = [part for kind in (FlatButton, KeyField) for part in card.card.findChildren(kind) if part.isVisible()]
    assert parts
    return [part.accessibleName() or part.objectName() for part in parts
            if part.y() < 0 or part.geometry().bottom() > part.parentWidget().rect().bottom()]


def test_every_row_reaches_the_right_edge_and_nothing_lies_behind_the_controls(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        card.more_bar.setChecked(True)
        draw(page, card)

        def look(*states):
            for name, does in states:
                does()
                settle(40)
                assert not holes(card), name
                assert not cut(card), name
        look(('pen', lambda: card.tabs[0].click()), ('pencil', lambda: card.choose_brush('pencil')), ('appear', lambda: card.tabs[1].click()),
             ('writing', lambda: card.set_appear('write_on')), ('a while', lambda: card.set_appear('custom')), ('frames off', lambda: card.tabs[2].click()),
             ('frames', lambda: card.sheet_on.click()), ('framed appear', lambda: card.tabs[1].click()), ('framed pen', lambda: card.tabs[0].click()))
        ground = card.card.grab().toImage()
        ratio = ground.devicePixelRatio()
        place = card.pages.mapTo(card.card, card.pages.rect().topRight())
        between = card.tiles['pen'].geometry().bottom() + 3     # between two lines of brushes
        inside, outside = (ground.pixelColor(round((place.x() + dx) * ratio), round((place.y() + between) * ratio)) for dx in (-9, 6))
        assert inside == outside                                # the page shows the card's own ground
        card.sheet_on.click()
        card.editor.start('paint_select')
        card.editor.choose_all()
        look(('chosen pen', lambda: card.tabs[0].click()), ('chosen', lambda: card.tabs[1].click()), ('chosen writing', lambda: card.set_appear('write_on')))
        assert not card.smooth_row.isVisibleTo(card.card)       # a finished stroke has its smoothing in its points


def test_a_number_alone_on_its_row_has_a_slider(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        card.tabs[1].click()
        assert not card.lone.isVisibleTo(card.card)
        card.set_appear('write_on')
        assert card.lone.isVisibleTo(card.card) and card.lone.value() == 100
        card.lone.setValue(250)
        card.lone.sliderReleased.emit()
        assert card.pen.speed == 2.5 and card.spins['speed'].value() == 250
        card.set_appear('custom')
        card.lone.setValue(35)
        assert card.pen.seconds == 3.5


def test_another_clip_hides_the_card_and_another_brush_changes_the_chosen(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card)
        card.editor.start('paint_select')
        card.editor.choose_all()
        card.choose_brush('chalk')
        assert strokes(card)[0]['tool'] == 'brush' and card.pen.brush != 'chalk'
        card._blend_chosen('lock_alpha')
        assert strokes(card)[0]['blend'] == 'lock_alpha' and card.pen.blend == 'normal'
        film = next((track, clip) for track in page.project.video_tracks for clip in track.clips if not cp.has_paint(clip.effects))
        page._video_clip_selected(film[0].id, film[1].id)
        assert not card.card.isVisibleTo(page) and not card.editor.active and not card.chosen


# ---------------------------------------------------------------- how strokes appear
def test_a_chosen_stroke_gets_a_way_of_appearing_at_the_playhead(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card)
        page._seek(1.)
        settle()
        card.editor.start('paint_select')
        card.editor.choose_all()
        card.set_appear('custom')
        stroke = strokes(card)[0]
        assert stroke['duration'] == 'custom' and abs(stroke['t0'] - 1000) < 2 and abs(stroke['t1'] - stroke['t0'] - 2000) < 1
        card.changed('seconds', .5, False)
        card.changed('seconds', None, False)
        assert abs(strokes(card)[0]['t1'] - strokes(card)[0]['t0'] - 500) < 1
        card.changed('start', .5, True)
        card.changed('start', None, False)
        assert (strokes(card)[0]['t0'], strokes(card)[0]['t1']) == (500, 1000)


def test_write_all_puts_the_strokes_one_after_another(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        for number in range(3):
            draw(page, card, wave(middle=60 + 70 * number, high=20), start=1000 + 4000 * number)
        steps = page.undo_stack.count()
        card.changed('total', 3., True)
        card.tabs[1].click()
        card.write_button.click()
        assert page.undo_stack.count() == steps + 1
        rows = strokes(card)
        assert all(stroke['duration'] == 'write_on' for stroke in rows)
        ends = [stroke['t0'] + cp.recorded_ms(stroke) / stroke['speed'] for stroke in rows]
        assert rows[0]['t0'] == 0 and all(abs(rows[index + 1]['t0'] - ends[index]) < 400 and rows[index + 1]['t0'] >= ends[index] - 1 for index in (0, 1))
        assert abs(ends[-1] - 3000) < 60
        assert pixels(card, 0)[..., 3].sum() < pixels(card, 1500)[..., 3].sum() < pixels(card, 3500)[..., 3].sum()
        page.undo_stack.undo()
        assert all(stroke['duration'] == 'constant' for stroke in strokes(card))


def test_how_much_is_written_takes_keyframes(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card)
        name = strokes(card)[0]['id']
        card.editor.start('paint_select')
        card.editor.choose_all()
        card.tabs[1].click()
        card.changed('trim.end', 0., True)                      # shown while dragged
        assert name not in card.stored_layer()['doc']['trims']
        card.changed('trim.end', None, False)
        card.diamonds['trim.end'].click()
        page._seek(1.)
        settle()
        card.changed('trim.end', 100., False)
        card.changed('trim.end', None, False)
        rows = card.stored_layer()['doc']['trims'][name]['keys']['end']
        assert [row[0] for row in rows] == [0, 1000] and [row[1] for row in rows] == [0., 1.]
        amount = [pixels(card, ms)[..., 3].sum() for ms in (0, 500, 1000)]
        assert amount[0] < amount[1] < amount[2]
        assert card.diamonds['trim.end'].state == 'on'


# ---------------------------------------------------------------- the sheet
def test_the_sheets_buttons_are_one_step_each(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card)
        first = card.stored_layer()['doc']['drawings'][0]['id']
        card.set_frame_by_frame(True)
        box, steps = card.sheet_box, page.undo_stack.count()
        assert cells(card) == [(first, sheets.HOLD)] and box.index() == 0
        box.new.click()
        assert box.index() == 1 and page.undo_stack.count() == steps + 1 and not card.strokes_here()
        draw(page, card, start=5000)
        box.copy.click()                                        # a copy of its own: changing it leaves the first
        assert box.index() == 2 and len(card.strokes_here()) == 1
        draw(page, card, wave(middle=60), start=9000)
        made = cells(card)
        assert len(card.strokes_here()) == 2 and made[1][0] != made[2][0]
        box.blank.click()
        assert box.index() == 3 and cells(card)[3][0] is None and not card.strokes_here()
        card.go_cell(1)
        card.changed('hold', 5, True)
        card.changed('hold', None, False)
        assert cells(card)[1][1] == 5
        box.strip.moved.emit(0, 3)
        assert [cell[0] for cell in cells(card)] == [made[1][0], made[2][0], first, None] and box.index() == 2
        box.remove.click()
        assert [cell[0] for cell in cells(card)] == [made[1][0], made[2][0], None]
        QTest.qWait(200)
        shot(card.card, 'card-sheet')
        while page.undo_stack.canUndo():
            page.undo_stack.undo()
        assert card.stored_layer()['doc']['sheet'] is None


def test_the_strip_follows_the_playhead_and_goes_where_it_is_clicked(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        card.set_frame_by_frame(True)
        for number in range(3):
            card.sheet_box._new(number)
        strip = card.sheet_box.strip
        strip.resize(340, strip.height())
        card.tabs[2].click()
        settle()

        def click(index):
            spot = strip.rects()[index].center()
            for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
                QApplication.sendEvent(strip, QMouseEvent(kind, spot, QPointF(strip.mapToGlobal(spot)), Qt.MouseButton.LeftButton,
                                                          Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        click(1)
        assert card.sheet_box.index() == 1 and strip.current == 1
        assert abs(card.source_ms() - cp.cell_start(card.stored_layer(), 1)) <= 1
        page._seek(cp.cell_start(card.stored_layer(), 2) / 1000 + .02)
        for _ in range(40):                                     # a timer follows the playhead
            QTest.qWait(50)
            if strip.current == 2:
                break
        assert strip.current == 2
        card.editor.start('brush')
        assert key(page, Qt.Key.Key_Comma) and strip.current == 1
        assert key(page, Qt.Key.Key_Period) and strip.current == 2
        before = len(cells(card))
        click(before)                                           # the dashed one
        assert len(cells(card)) == before + 1 and card.sheet_box.index() == before
        spots = [strip.rects()[0].center(), strip.rects()[2].center() + QPointF(6, 0)]
        order = [cell[0] for cell in cells(card)]
        for kind, spot in ((QEvent.Type.MouseButtonPress, spots[0]), (QEvent.Type.MouseMove, spots[1]), (QEvent.Type.MouseButtonRelease, spots[1])):
            QApplication.sendEvent(strip, QMouseEvent(kind, spot, QPointF(strip.mapToGlobal(spot)), Qt.MouseButton.LeftButton,
                                                      Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        assert [cell[0] for cell in cells(card)] == [order[1], order[2], order[0], *order[3:]]


def test_after_the_last_drawing_and_the_frame_rate(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card)
        card.set_frame_by_frame(True)
        card.sheet_box._new(0)
        card.after.chosen.emit('loop')
        assert card.stored_layer()['doc']['sheet']['after'] == 'loop'
        assert sheets.current(card.stored_layer(), 4 * 1000 / 12 + 10) == 0         # the round begins again
        card.changed('fps', 24., True)
        card.changed('fps', None, False)
        assert card.stored_layer()['doc']['fps'] == 24.
        card.after.chosen.emit('blank')
        assert cp.drawing_at(card.stored_layer(), 3900) is None


# ---------------------------------------------------------------- the sheet without a window
def test_the_sheet_model_keeps_drawings_when_it_is_switched_off_and_on():
    layer = sheets.switched(cp.new_layer(480, 270), True, 0.)
    layer, index = sheets.new_drawing(layer, 0)
    layer, index = sheets.new_drawing(layer, index)
    assert index == 2 and len(layer['doc']['sheet']['cells']) == 3
    off = sheets.switched(layer, False, 0.)
    assert off['doc']['sheet'] is None and len(off['doc']['drawings']) == 3
    on = sheets.switched(off, True, 0.)
    assert [cell['drawing'] for cell in on['doc']['sheet']['cells']] == [drawing['id'] for drawing in on['doc']['drawings']]
    assert sheets.neighbour(on, 0., -1) is None and sheets.neighbour(on, 0., 1) == 1
    only, index = sheets.removed(sheets.switched(cp.new_layer(480, 270), True, 0.), 0)
    assert only['doc']['sheet']['cells'] and index == 0        # a sheet keeps one cell


# ---------------------------------------------------------------- ways in
def test_the_media_pool_makes_a_paint_layer_with_the_brush_in_the_hand(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMenu
    from tests.studio_layers import studio
    with studio(tmp_path, monkeypatch) as page:
        panel, menu = page.media_pool_panel, QMenu()
        panel._add_new_actions(menu)
        action = next(action for action in menu.actions() if action.text() == '画笔图层')
        action.trigger()
        settle()
        card = page.paint_card
        assert card.usable() and card.editor.active and card.editor.tool == 'brush'
        draw(page, card)
        assert len(strokes(card)) == 1
        monkeypatch.setattr(ps, 'available', lambda: False)
        menu = QMenu()
        panel._add_new_actions(menu)
        assert '画笔图层' not in [action.text() for action in menu.actions()]
