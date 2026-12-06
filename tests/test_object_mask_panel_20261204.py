"""2026-12-04 (user, three drafts merged): the mask tool panel and the tools on the picture.

2026-12-06 (user): the steps are gone and the panel is a card of 视频; selecting is the timeline's
object mask tool. One card per mask, the uses as real pictures of the paused frame. On the picture:
a dock drawn into the mask guide layer, whose buttons take real clicks on the mask canvas.
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from .test_w2e_object_mask_and_tracking import await_gui, drag, movie, on_canvas, studio_masks  # noqa: F401


def steps(panel):
    return {number: card.state for number, card in panel.steps.items()}


def settled(control):
    await_gui(lambda: not control.preview_timer.isActive())


def test_the_panel_lists_the_masks_without_steps_and_a_mask_gets_a_card(studio_masks):
    """2026-12-06 (user): no steps to walk through. The panel lists the masks; with one chosen its
    追踪 and 用途 sections are open. Selecting itself is the timeline's object mask tool on the picture."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    page, control = studio_masks
    panel, buttons = control.panel, control.panel.controls
    assert control.tool == 'box'
    assert panel.stepper.isHidden() and all(card.isHidden() for card in panel.steps.values())
    assert panel.idle_hint.isVisible() and 'P' in panel.idle_hint.text() and 'Alt' in panel.idle_hint.text()
    assert not panel.mask_rows and not buttons['new'].isVisible() and not panel.more.is_expanded()
    control.set_tool('rect')
    drag(control, (30, 20), (90, 60))
    first = control.current()
    await_gui(lambda: panel.steps[2].isVisible() and panel.steps[3].isVisible())
    assert panel.steps[1].isHidden() and not panel.idle_hint.isVisible()
    assert all(card.state == 'open' and card.badge.isHidden() for card in panel.steps.values())
    row = panel.mask_rows[first.id]
    assert row.findChild(type(panel.status), 'maskChip').text() == '仅选区'
    assert panel.actions.parentWidget() is row
    assert buttons['new'].isVisible()
    QTest.mouseClick(panel.steps[2].header, Qt.LeftButton)              # a header press folds nothing
    assert panel.steps[2].state == 'open'
    buttons['mosaic'].click()
    await_gui(lambda: panel.mask_rows[first.id].findChild(type(panel.status), 'maskChip').text() == '打码')
    assert panel.steps[2].isVisible() and panel.steps[3].isVisible()
    control.new_mask()
    await_gui(lambda: panel.steps[2].isHidden() and panel.idle_hint.isVisible())
    drag(control, (100, 30), (130, 70))
    second = control.current()
    await_gui(lambda: list(panel.mask_rows) == [first.id, second.id])
    QTest.mouseClick(panel.mask_rows[first.id].thumb, Qt.LeftButton)    # a card selects its mask
    assert control.selected == first.id and panel.actions.parentWidget() is panel.mask_rows[first.id]
    assert all(panel.more.isAncestorOf(buttons[key]) for key in ('invert', 'feather_guide', 'tint_red', 'start_ms', 'end_ms',
                                                                 'keyframes', 'unload'))
    assert panel.step_box.count() == 3 and [button.text()[:2] for button in panel.step_bar.buttons] == ['超精', '标准', '极速']
    panel.step_bar.buttons[2].click()
    assert control.track_step == 5


def test_the_uses_are_shown_as_pictures_of_the_paused_frame(studio_masks):
    from twobyteasr.studio.object_mask_panel import USE_ORDER
    page, control = studio_masks
    panel = control.panel
    settled(control)
    assert panel.hero.picture is not None and all(tile.picture is None for tile in panel.tiles.values())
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
    assert 'replace' not in control.canvas.dock.buttons
    assert at(cutout, *inside) == at(plain, *inside) and at(cutout, *outside).lightness() < 60    # checkerboard
    # The card shows the selection in the highlight colour, then the use once there is one.
    thumb = panel.mask_rows[mask.id].thumb
    before = thumb.pixmap().toImage()
    panel.controls['cover'].click()
    settled(control)
    after = panel.mask_rows[mask.id].thumb.pixmap().toImage()
    assert not before.isNull() and before != after
    assert panel.controls['cover'].isChecked()


def test_the_dock_on_the_picture_is_part_of_the_guide_layer_and_takes_clicks(studio_masks):
    """2026-12-06 (user, draft C): shapes always; with a mask chosen its uses, 追踪 and 新蒙版."""
    from PySide6.QtCore import QSize, Qt
    from PySide6.QtTest import QTest
    page, control = studio_masks
    canvas, dock = control.canvas, control.canvas.dock
    settled(control)
    assert dock.isHidden() and canvas.dock_shown                        # never a widget on screen; drawn instead
    assert dock.area().top() < canvas.height()/4
    shown = {key for key, button in dock.buttons.items() if not button.isHidden()}
    assert shown == {'shape_box', 'shape_rect', 'shape_ellipse', 'shape_pen', 'undo', 'done'}
    assert dock.buttons['shape_box'].isChecked()

    def centre(key):
        settled(control)
        return dock.origin + dock.buttons[key].geometry().center()
    QTest.mouseClick(canvas, Qt.LeftButton, pos=centre('shape_rect'))
    assert control.tool == 'rect'
    drag(control, (30, 40), (90, 80))
    first = control.current()
    settled(control)
    assert all(not dock.buttons['use_' + use].isHidden() for use in ('mosaic', 'blur', 'grade', 'cover', 'foreground', 'cutout'))
    assert not dock.buttons['track'].isHidden() and not dock.buttons['new'].isHidden()
    QTest.mouseClick(canvas, Qt.LeftButton, pos=centre('use_mosaic'))
    assert control.current().use == 'mosaic'
    settled(control)
    assert dock.buttons['use_mosaic'].isChecked()
    drag(control, (40, 30), (100, 70))                                  # drawn again: the same mask, this frame
    assert control.current().id == first.id and len(control.masks()) == 1
    QTest.mouseClick(canvas, Qt.LeftButton, pos=centre('new'))
    assert control.selected is None
    drag(control, (100, 20), (130, 60))
    assert len(control.masks()) == 2
    QTest.mouseClick(canvas, Qt.LeftButton, pos=centre('undo'))
    assert len(control.masks()) == 1
    assert not dock.place(QSize(128, 120), True)
    assert dock.place(canvas.size(), True)
    QTest.mouseClick(canvas, Qt.LeftButton, pos=centre('done'))
    assert not page.object_mask_button.isChecked() and not page.object_mask_tool_button.isChecked()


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


def test_six_use_tiles_fit_the_940_high_window(studio_masks):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QScrollArea
    page, control = studio_masks
    page.resize(1520, 940)
    control.set_tool('rect')
    drag(control, (30, 20), (90, 60))
    settled(control)
    tile = control.panel.tiles['cutout']
    area = tile.parentWidget()
    while not isinstance(area, QScrollArea):
        area = area.parentWidget()
    # The themed 940 px Studio window leaves 468 px for the inspector viewport.
    area.setFixedHeight(468)
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()
    # 2026-12-06: the tiles are part of the long 视频 page now, so they scroll with it.
    for tile in control.panel.tiles.values():
        assert tile.isVisible() and tile.height() <= 100
        assert tile.height() - tile.PICTURE >= 40  # room for both lines
    area.ensureWidgetVisible(control.panel.tiles['cutout'])
    QApplication.processEvents()
    y = control.panel.tiles['cutout'].mapTo(area.viewport(), QPoint(0, 0)).y()
    assert 0 <= y < area.viewport().height()


def test_tracking_range_shows_distinct_positions_on_short_clips():
    from twobyteasr.studio.object_mask_panel import tracking_range_text
    assert tracking_range_text(0, 967) == '00:00.0–00:01.0'
    assert tracking_range_text(12001, 12002) == '00:12.001–00:12.002'
    assert tracking_range_text(3599950, 3600050) == '01:00:00.0–01:00:00.1'
    assert tracking_range_text(1000, 63000) == '00:00:01–00:01:03'

def test_download_stays_above_steps_after_selection(studio_masks, monkeypatch):
    from twobyteasr.media import sam2_engine
    from twobyteasr.timeline.object_masks import Shape
    page, c = studio_masks
    monkeypatch.setattr(sam2_engine, 'status', lambda: 'no-model')
    monkeypatch.setattr(sam2_engine, 'loaded', lambda: False)
    c.reflect()
    assert c.panel.engine_offer.isVisible() and '建议下载' in c.panel.engine_badge.text()
    c.commit_shape(Shape.box('rect', (.2,.2,.5,.6)))
    assert c.panel.steps[1].isHidden() and c.panel.engine_offer.get.isVisible()
    assert c.panel.engine_offer.get.isEnabled()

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
