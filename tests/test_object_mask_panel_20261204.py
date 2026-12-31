"""2026-12-04 (user, three drafts merged): the mask tool panel and the tools on the picture.

2026-12-06 (user): the steps are gone and the panel is a card of 视频; selecting is the timeline's
object mask tool. One card per mask, the uses as real pictures of the paused frame. On the picture:
a dock drawn into the mask guide layer, whose buttons take real clicks on the mask canvas.

2026-12-08 (user, draft C 「跟着对象走」): the buttons sit beside the object (a bubble with 追踪整段 and
the uses); the chosen mask's card has three pages, 追踪 / 用途 / 边缘.
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from .test_w2e_object_mask_and_tracking import await_gui, drag, movie, on_canvas, studio_masks  # noqa: F401


def settled(control):
    await_gui(lambda: not control.preview_timer.isActive())


def chip(panel, mask):
    return panel.mask_rows[mask.id].findChild(type(panel.status), 'maskChip').text()


def test_the_panel_lists_the_masks_and_the_chosen_one_has_three_pages(studio_masks):
    """2026-12-08 (draft C): one card per mask; the chosen one holds 追踪 / 用途 / 边缘, one page at a time."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    page, control = studio_masks
    panel, buttons = control.panel, control.panel.controls
    assert control.tool == 'box'
    assert panel.idle_hint.isVisible() and 'P' in panel.idle_hint.text() and 'Alt' in panel.idle_hint.text()
    assert not panel.mask_rows and not buttons['new'].isVisible() and not panel.actions.isVisible()
    control.set_tool('rect')
    drag(control, (30, 20), (90, 60))
    first = control.current()
    await_gui(lambda: panel.actions.isVisible() and panel.pages['track'].isVisible())
    assert not panel.idle_hint.isVisible()
    assert [key for key, tab in panel.tabs.items() if tab.isVisible()] == ['track', 'use', 'edge']
    assert panel.pages['use'].isHidden() and panel.pages['edge'].isHidden()
    assert chip(panel, first) == '仅选区'
    assert panel.mask_rows[first.id].isAncestorOf(panel.actions)
    assert buttons['new'].isVisible() and buttons['both'].isVisible() and not buttons['mosaic'].isVisible()
    assert panel.step_box.count() == 3 and [button.text()[:2] for button in panel.step_bar.buttons] == ['超精', '标准', '极速']
    panel.step_bar.buttons[2].click()
    assert control.track_step == 5
    panel.tabs['use'].click()
    assert buttons['mosaic'].isVisible() and not buttons['both'].isVisible()
    buttons['mosaic'].click()
    await_gui(lambda: chip(panel, first) == '打码')
    assert panel.tab == 'use' and panel.tabs['use'].text() == '用途 · 打码'       # the page stays; its tab says the use
    panel.tabs['edge'].click()
    assert all(panel.pages['edge'].isAncestorOf(buttons[key]) and buttons[key].isVisible()
               for key in ('feather', 'expand', 'edge', 'invert', 'feather_guide', 'tint_red', 'start_ms', 'end_ms',
                           'keyframes'))
    assert panel.pages['edge'].isAncestorOf(buttons['unload'])          # shown once a model is in memory
    control.new_mask()
    await_gui(lambda: not panel.actions.isVisible() and panel.idle_hint.isVisible())
    drag(control, (100, 30), (130, 70))
    second = control.current()
    await_gui(lambda: list(panel.mask_rows) == [first.id, second.id])
    assert panel.tab == 'track'                                         # another mask starts on 追踪
    assert panel.mask_rows[second.id].isAncestorOf(panel.actions)
    QTest.mouseClick(panel.mask_rows[first.id].thumb, Qt.LeftButton)    # a card selects its mask
    await_gui(lambda: control.selected == first.id and panel.mask_rows[first.id].isAncestorOf(panel.actions))
    # The other card stays in the list, with its own 「追踪」 button.
    assert panel.mask_rows[second.id].follow.isVisible()


def test_the_uses_are_shown_as_pictures_of_the_paused_frame(studio_masks):
    from twobyteasr.studio.object_mask_panel import USE_ORDER
    page, control = studio_masks
    panel = control.panel
    settled(control)
    assert all(tile.picture is None for tile in panel.tiles.values())
    control.set_tool('rect')
    drag(control, (30, 20), (90, 60))
    mask = control.current()
    settled(control)
    previews = control.previews
    assert all(panel.tiles[use].picture is not None for use in USE_ORDER)
    plain, cover, cutout = previews.plain(), previews.image(mask, 'cover'), previews.image(mask, 'cutout')
    width, height = plain.width(), plain.height()

    def at(image, col, row):                                            # frame pixels (144 x 88) on the small picture
        return image.pixelColor(int(col*width/144), int(row*height/88))

    inside, outside = (60, 40), (120, 75)
    assert at(cover, *inside).lightness() == 0 and at(cover, *outside) == at(plain, *outside)
    assert previews.image(mask, 'cover') is cover                       # made once per frame and mask
    replacement = at(panel.tiles['replace'].picture, *inside)
    assert replacement.lightness() >= 95 and replacement.saturation() >= 100
    assert replacement.name() == mask.replacement_color
    control.style('replacement_color', '#15a3ce')
    settled(control)
    assert at(panel.tiles['replace'].picture, *inside).name() == '#15a3ce'
    assert at(cutout, *inside) == at(plain, *inside) and at(cutout, *outside).lightness() < 60    # checkerboard
    # 2026-12-08: each row's picture is drawn around the object, not the whole frame.
    left, top, wide, tall = previews.focus(mask)
    assert left < 30/144 and left+wide > 90/144 and top < 20/88 and top+tall > 60/88 and wide < 1
    assert panel.tiles['cover'].focus == previews.focus(mask)
    # The card shows the selection in the highlight colour, then the use once there is one.
    thumb = panel.mask_rows[mask.id].thumb
    before = thumb.pixmap().toImage()
    panel.controls['cover'].click()
    settled(control)
    after = panel.mask_rows[mask.id].thumb.pixmap().toImage()
    assert not before.isNull() and before != after
    assert panel.controls['cover'].isChecked()


def test_the_use_pictures_show_the_part_of_the_frame_around_the_object():
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage
    from twobyteasr.studio.object_mask_panel import cover_source
    image, row = QImage(320, 180, QImage.Format_RGB32), QRectF(0, 0, 72, 40)
    whole = cover_source(row, image)
    assert whole.height() == 180 or whole.width() == 320
    near = cover_source(row, image, (.5, .5, .2, .2))
    assert near.width() < 160 and near.contains(QRectF(160, 90, 64, 36))
    assert abs(near.width()/near.height() - 72/40) < .01                # the row's own shape: nothing is stretched
    corner = cover_source(row, image, (.9, .9, .3, .3))                  # an object at the edge: kept inside
    assert corner.right() <= 320 and corner.bottom() <= 180 and corner.left() >= 0
    assert cover_source(row, image, (0, 0, 1, 1)).width() <= 320


def test_the_tools_on_the_picture_sit_beside_the_object_and_take_clicks(studio_masks):
    """2026-12-08 (user, draft C): shapes on top; with a mask chosen a bubble beside it holds
    追踪整段 and the uses. Never a widget on screen: drawn into the guide layer, clicked on the canvas."""
    from PySide6.QtCore import QPoint, QSize, Qt
    from PySide6.QtTest import QTest
    page, control = studio_masks
    canvas, dock = control.canvas, control.canvas.dock
    settled(control)
    assert dock.isHidden() and canvas.dock_shown
    assert dock.islands['shapes'].geometry().top() < canvas.height()/4 and dock.islands['bubble'].isHidden()
    shown = {key for key, button in dock.buttons.items()
             if not button.isHidden() and not button.parentWidget().isHidden()}
    assert shown == {'shape_box', 'shape_rect', 'shape_ellipse', 'shape_pen', 'undo', 'freeze', 'done'}
    assert dock.buttons['shape_box'].isChecked()

    def click(key):
        settled(control)
        spot = dock.centre(key)
        assert dock.button_at(spot) is dock.buttons[key], (key, spot, dock.island_at(spot))
        QTest.mouseClick(canvas, Qt.LeftButton, pos=spot)
    click('shape_rect')
    assert control.tool == 'rect'
    drag(control, (30, 40), (90, 80))
    first = control.current()
    settled(control)
    bubble, box = dock.islands['bubble'], control.object_rect().toRect()
    assert not bubble.isHidden() and not bubble.geometry().intersects(box)          # beside it, never on it
    assert all(not dock.buttons['use_' + use].isHidden()
               for use in ('mosaic', 'blur', 'grade', 'cover', 'replace', 'foreground'))
    assert dock.buttons['use_cutout'].isHidden()
    assert all(not dock.buttons[name].isHidden() for name in ('static', 'fixed'))
    assert not dock.buttons['track'].isHidden() and not dock.buttons['new'].isHidden()
    assert dock.buttons['track_backward'].isHidden() and dock.buttons['track_forward'].isHidden()
    click('track_more')                                                 # ▾ : only towards the start / the end
    settled(control)
    assert not dock.buttons['track_backward'].isHidden() and not dock.buttons['track_forward'].isHidden()
    click('track_more')
    click('use_mosaic')
    assert control.current().use == 'mosaic'
    settled(control)
    assert dock.buttons['use_mosaic'].isChecked() and control.panel.controls['mosaic'].isChecked()
    # Dragged by its body it stays where it was put.
    home = bubble.geometry().topLeft()
    grip = dock.rect_of('reselect').topLeft() - QPoint(40, 0)
    assert dock.island_at(grip) == 'bubble' and dock.button_at(grip) is None
    QTest.mousePress(canvas, Qt.LeftButton, pos=grip)
    # An object near the bottom already puts the panel at the clamp.
    # Drag toward the middle so this tests movement, not overscroll.
    shift = QPoint(0, -24 if bubble.geometry().center().y() > canvas.height()/2 else 24)
    QTest.mouseMove(canvas, grip + shift)
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=grip + shift)
    settled(control)
    assert len(control.masks()) == 1 and control.current().id == first.id           # the drag drew nothing
    moved = bubble.geometry().topLeft()
    assert moved != home and not bubble.geometry().intersects(control.object_rect().toRect())
    drag(control, (40, 30), (100, 70))                                  # drawn again: the same mask, this frame
    assert control.current().id == first.id and len(control.masks()) == 1
    click('new')
    assert control.selected is None
    drag(control, (100, 20), (130, 60))
    assert len(control.masks()) == 2
    click('undo')
    assert len(control.masks()) == 1
    assert not dock.place(QSize(128, 120))
    assert dock.place(canvas.size())
    click('done')
    assert not page.object_mask_button.isChecked() and not page.object_mask_tool_button.isChecked()


def test_tracking_shows_how_far_how_fast_and_where_the_object_was_missing(studio_masks):
    """2026-12-08 (draft C): a ring with the percentage, speed and time left; stretches without the
    object are hatched on the bar; afterwards a card says what was done."""
    from time import monotonic
    from twobyteasr.studio.object_mask_ui import absent_spans
    from twobyteasr.timeline.object_masks import Shape
    page, control = studio_masks
    panel, dock = control.panel, control.canvas.dock
    control.set_tool('rect')
    drag(control, (30, 20), (90, 60))
    mask = control.current()
    await_gui(lambda: panel.actions.isVisible())
    low, high = control.track_bounds(mask)
    assert (low, high) == (0, 900) and control.track_info() is None
    control.tracking, control.cancel = (object(), control._identity(), mask), None
    control._track_anchor, control._track_direction, control._track_started = 0, 'forward', monotonic() - 2
    control.track_span, control._track_gaps, control._absent_from = (0, 450, 450), [(200, 300)], None
    info = control.track_info()
    assert info['tone'] == 'run' and info['percent'] == 50 and info['title'] == '正在追踪 · 往结尾'
    assert '0.5 / 0.9 秒' in info['detail'] and '倍速' in info['detail'] and '还要约' in info['detail']
    assert info['bar'][:5] == (0, 900, 0, 450, 450) and info['bar'][5] == ((200, 300),)
    control._absent_from = 400
    looking = control.track_info()
    assert looking['tone'] == 'absent' and '不在画面' in looking['title']
    dock.reflect(mask, control.tool, True)
    assert dock.islands['bubble'].isHidden() and not dock.islands['absent'].isHidden() and not dock.islands['strip'].isHidden()
    assert not dock.buttons['stop'].isHidden() and dock.islands['progress'].isHidden()
    control._absent_from = None
    dock.reflect(mask, control.tool, True)
    assert not dock.islands['progress'].isHidden() and dock.islands['absent'].isHidden()
    assert '倍速' in dock.run_title.text() and dock.strip_bar.absent == ((200, 300),)
    panel._reflect_tracking(control.masks(), mask)
    assert panel.state_card.isVisible() and panel.controls['pause'].isVisible() and not panel.controls['both'].isVisible()
    control.tracking = None
    control.track_span = None
    # Afterwards: the keys that hold no object are the hatched stretches.
    from twobyteasr.timeline.object_masks import Key
    empty = Shape('bitmap', size=(144, 88), crop=(0, 0, 0, 0))          # what tracking writes for "not in view"
    keyed = mask.with_keys([Key(300, empty), Key(400, empty), Key(500, mask.keys[0].shape)])
    assert absent_spans(keyed) == ((300, 500),)
    control.track_summary = dict(mask=mask.id, tone='done', title='追踪完成 · 用时 2 秒', detail='有轮廓 0.7 秒 · 目标不在画面 0.2 秒（1 段） · 0.5 倍速')
    panel._reflect_tracking(control.masks(), keyed)
    assert panel.state_card.isVisible() and '追踪完成' in panel.state_card.title.text()
    assert panel.controls['replay'].isVisible() and panel.controls['to_use'].isVisible() and not panel.controls['pause'].isVisible()
    assert panel.track_bar.absent == ((300, 500),)
    panel.controls['to_use'].click()
    assert panel.tab == 'use'


def test_selected_object_remains_tinted_with_a_use(studio_masks):
    from twobyteasr.studio.object_mask_ui import GUIDE_SLOT
    page, control = studio_masks
    control.set_tool('rect')
    drag(control, (30, 20), (90, 60))
    inside, edge = on_canvas(control, 60, 40), on_canvas(control, 30, 40)

    def guide(point):
        settled(control)
        raster = control.rasters[GUIDE_SLOT]
        return raster.pixelColor(point*raster.devicePixelRatio())

    assert guide(inside).alpha() > 80 and guide(edge).alpha() > 200     # a selection only: filled
    control.panel.controls['grade'].click()
    assert guide(inside).alpha() > 80 and guide(edge).alpha() > 200     # a use: the picture shows through
    control.panel.controls['grade'].click()
    assert guide(inside).alpha() > 80


def test_the_use_rows_fit_the_940_high_window(studio_masks):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication, QScrollArea
    page, control = studio_masks
    page.resize(1520, 940)
    control.set_tool('rect')
    drag(control, (30, 20), (90, 60))
    settled(control)
    control.panel.set_tab('use')
    tile = control.panel.tiles['cutout']
    area = tile.parentWidget()
    while not isinstance(area, QScrollArea):
        area = area.parentWidget()
    # The themed 940 px Studio window leaves 468 px for the inspector viewport.
    area.setFixedHeight(468)
    QApplication.processEvents()
    # 2026-12-08 (user: 「圖更大更明顯…空白空間太多」): the six uses are pictures two to a line,
    # filling the card's width; 抠出到新轨道 is a line of its own under them. They scroll with the
    # long 视频 page.
    from twobyteasr.studio.object_mask_panel import USE_ORDER, UseTile
    tiles = [control.panel.tiles[use] for use in USE_ORDER[:-1]]
    assert all(isinstance(tile, UseTile) and tile.isVisible() for tile in tiles)
    assert all(tile.height() >= 96 and tile.width() >= 170 for tile in tiles)
    for left, right in zip(tiles[::2], tiles[1::2]):
        assert left.y() == right.y() and left.x() < right.x() and left.width() == right.width()
    page_width = control.panel.pages['use'].width()
    assert tiles[0].width() + tiles[1].width() >= page_width - 14      # nothing left empty beside them
    assert all(tile.picture_rect().width() >= tile.width() - 2 for tile in tiles)   # the picture is the tile
    row = control.panel.tiles['cutout']
    assert row.isVisible() and row.width() >= page_width - 2 and row.PICTURE.width() >= 100
    area.ensureWidgetVisible(control.panel.tiles['cutout'])
    QApplication.processEvents()
    y = control.panel.tiles['cutout'].mapTo(area.viewport(), QPoint(0, 0)).y()
    assert 0 <= y < area.viewport().height()


def test_the_chosen_mask_card_comes_into_view(studio_masks):
    """2026-12-08: the card grows when a mask is chosen; on the long 视频 page its buttons were left
    below the edge of the panel until one scrolled."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication, QScrollArea
    page, control = studio_masks
    page.resize(1520, 940)
    area = control.panel.parentWidget()
    while not isinstance(area, QScrollArea):
        area = area.parentWidget()
    area.setFixedHeight(468)
    QApplication.processEvents()
    area.verticalScrollBar().setValue(0)
    control.set_tool('rect')
    drag(control, (30, 20), (90, 60))
    settled(control)
    row = control.panel.mask_rows[control.current().id]

    def shown():
        top = row.mapTo(area.viewport(), QPoint(0, 0)).y()
        return top >= 0 and top + min(row.height(), area.viewport().height() - 12) <= area.viewport().height()
    await_gui(shown, lambda: (row.mapTo(area.viewport(), QPoint(0, 0)).y(), row.height(), area.viewport().height()))


def test_tracking_range_shows_distinct_positions_on_short_clips():
    from twobyteasr.studio.object_mask_panel import tracking_range_text
    assert tracking_range_text(0, 967) == '00:00.0–00:01.0'
    assert tracking_range_text(12001, 12002) == '00:12.001–00:12.002'
    assert tracking_range_text(3599950, 3600050) == '01:00:00.0–01:00:00.1'
    assert tracking_range_text(1000, 63000) == '00:00:01–00:01:03'

def test_download_offer_stays_above_the_cards_after_selection(studio_masks, monkeypatch):
    from twobyteasr.media import sam2_engine
    from twobyteasr.timeline.object_masks import Shape
    page, c = studio_masks
    monkeypatch.setattr(sam2_engine, 'status', lambda: 'no-model')
    monkeypatch.setattr(sam2_engine, 'loaded', lambda: False)
    c.reflect()
    assert c.panel.engine_offer.isVisible() and '建议下载' in c.panel.engine_badge.text()
    c.commit_shape(Shape.box('rect', (.2,.2,.5,.6)))
    assert c.panel.engine_offer.get.isVisible() and c.panel.engine_offer.get.isEnabled()
    from PySide6.QtCore import QPoint
    row = c.panel.mask_rows[c.current().id]
    await_gui(lambda: row.isVisible() and row.mapTo(c.panel, QPoint(0, 0)).y() > 0)
    assert c.panel.engine_offer.mapTo(c.panel, QPoint(0, 0)).y() < row.mapTo(c.panel, QPoint(0, 0)).y()

def test_expansion_moves_visible_selection_on_canvas(studio_masks):
    from twobyteasr.studio.object_mask_ui import GUIDE_SLOT
    page, c = studio_masks
    c.set_tool('rect')
    drag(c, (30,30),(80,65))
    probe = on_canvas(c,25,45)
    def opacity():
        settled(c)
        r = c.rasters[GUIDE_SLOT]
        return r.pixelColor(probe*r.devicePixelRatio()).alpha()
    assert opacity() == 0
    c.panel.controls['expand'].setValue(8)
    assert opacity() > 80


def test_a_use_shows_its_own_setting_right_under_the_pictures(studio_masks, monkeypatch):
    """2026-12-08: 色块 shows its colour on a line (not a small text button), and the colour is
    chosen in the 样式 page's popup, never the Windows colour box."""
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QColorDialog
    from twobyteasr.caption_style import studio_fill_editors
    page, control = studio_masks
    panel, buttons = control.panel, control.panel.controls
    control.set_tool('rect')
    drag(control, (30, 20), (90, 60))
    settled(control)
    panel.set_tab('use')
    assert not buttons['choose_color'].isVisible() and not panel.slider_rows['strength'].isVisible()
    buttons['mosaic'].click()
    await_gui(lambda: panel.slider_rows['strength'].isVisible())
    buttons['replace'].click()
    await_gui(lambda: buttons['choose_color'].isVisible())
    assert not panel.slider_rows['strength'].isVisible() and not panel.use_extras.isVisible()
    row = buttons['choose_color']
    assert row.colour.name() == control.current().replacement_color and row.width() >= panel.pages['use'].width() - 2
    asked = []
    monkeypatch.setattr(QColorDialog, 'getColor', lambda *args, **kwargs: asked.append('windows') or QColor())
    monkeypatch.setattr(studio_fill_editors, 'pick_colour',
                        lambda parent, initial, title, *rest, **more: asked.append((QColor(initial).name(), title)) or None)
    before = control.current().replacement_color
    row.click()
    assert asked == [(before, '色块颜色')] and control.current().replacement_color == before     # closed: nothing changes
    monkeypatch.setattr(studio_fill_editors, 'pick_colour', lambda *args, **more: QColor('#15a3ce'))
    row.click()
    await_gui(lambda: control.current().replacement_color == '#15a3ce')
    assert row.colour.name() == '#15a3ce'


def test_the_edge_page_shows_what_each_control_does(studio_masks):
    """2026-12-08 (user: 「邊緣頁…一眼就知道是做什麼的」): each slider has a small picture that
    follows its value and words at both ends; inside / outside is two pictures to pick from."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from twobyteasr.studio.object_mask_panel import EdgeRow, SideChoice
    page, control = studio_masks
    panel, buttons = control.panel, control.panel.controls
    control.set_tool('rect')
    drag(control, (30, 20), (90, 60))
    settled(control)
    panel.set_tab('edge')
    ends = dict(feather=['清晰', '柔和'], expand=['收缩', '扩张'], edge=['平滑', '锐利'])
    for field, words in ends.items():
        row = panel.slider_rows[field]
        assert isinstance(row, EdgeRow) and row.isVisible() and [label.text() for label in row.ends] == words
        assert row.glyph.kind == field and row.glyph.isVisible()
    control.style('expand', 30)
    await_gui(lambda: panel.slider_rows['expand'].glyph.value == 30)

    def drawn(glyph):
        return glyph.grab().toImage()

    grown = drawn(panel.slider_rows['expand'].glyph)
    control.style('expand', -30)
    await_gui(lambda: panel.slider_rows['expand'].glyph.value == -30)
    assert drawn(panel.slider_rows['expand'].glyph) != grown            # the picture is of this value
    choice = buttons['invert']
    assert isinstance(choice, SideChoice) and not choice.isChecked() and choice.WORDS == ('处理选区里面', '处理选区外面')
    inside, outside = (half.center().toPoint() for half in choice.halves())
    QTest.mouseClick(choice, Qt.LeftButton, pos=outside)
    await_gui(lambda: control.current().invert)
    QTest.mouseClick(choice, Qt.LeftButton, pos=outside)                # the half already chosen: stays
    assert control.current().invert and choice.isChecked()
    QTest.mouseClick(choice, Qt.LeftButton, pos=inside)
    await_gui(lambda: not control.current().invert)
    assert not choice.isChecked()
    assert panel.pages['edge'].isAncestorOf(buttons['feather_guide']) and buttons['feather_guide'].isChecked()

