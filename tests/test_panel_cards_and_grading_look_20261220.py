"""2026-12-20 (user): asset cards did not stand apart from the ground; the 调色 rows were thin and hard to make out.

The approved draft: cards on a darker tray, each with a fine edge and a darker lower edge, sounds on a
near-black picture ground, a tag colour per kind, the chosen card's edge in the accent; 调色 sliders with a
thick track that fills from the middle mark, a 16 px white knob (the draft drew 20, the user asked for
smaller), value boxes that show the sign, each group in one card.
"""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QUndoStack, QValidator
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabWidget, QWidget

from twobyteasr.design.tray_colours import tray_colours
from twobyteasr.design.ui_theme import THEMES, contrast_ratio, theme_definition

from tests.test_w2d_color_grading_and_scopes import tiny_project  # noqa: F401 - fixture

APP = QApplication.instance() or QApplication([])


def near(colour, wanted, slack=3):
    colour, wanted = QColor(colour), QColor(wanted)
    return all(abs(a - b) <= slack for a, b in zip(colour.getRgb()[:3], wanted.getRgb()[:3]))


def pixel(image, x, y):
    return image.pixelColor(int(x), int(y))


def shown(widget, width, height):
    widget.resize(width, height)
    widget.show()
    for _ in range(3):
        APP.processEvents()
    return widget


# ---------------------------------------------------------------- the 调色 slider
def slider(low, high, value, width=300):
    from twobyteasr.studio.edged_controls import CentreSlider
    slide = CentreSlider()
    slide.setRange(low, high)
    slide.set_colours(tray_colours())
    slide.setValue(value)
    return shown(slide, width, 22)


def test_fill_span_runs_from_the_zero_mark_on_a_centred_range():
    from twobyteasr.studio.edged_controls import centred, fill_span
    assert centred(-100, 100) and centred(-180, 180) and not centred(0, 100) and not centred(-50, 100)
    assert fill_span(-100, 100, knob=190, zero=150, left=8) == (150, 190)          # positive: rightwards from zero
    assert fill_span(-100, 100, knob=120, zero=150, left=8) == (120, 150)          # negative: leftwards to zero
    assert fill_span(-100, 100, knob=150, zero=150, left=8) == (150, 150)          # zero: nothing
    assert fill_span(0, 100, knob=190, zero=8, left=0) == (0, 190)                 # from zero up: from the left end


@pytest.mark.parametrize('value', (36, 100, 1))
def test_a_positive_value_fills_rightwards_from_the_middle(value):
    slide = slider(-100, 100, value)
    try:
        fill, knob, track = slide.fill_rect(), slide.knob_rect(), slide.track_rect()
        assert abs(slide.zero_x() - track.center().x()) <= 1                       # the mark is the middle of the track
        assert fill.left() == slide.zero_x() and fill.right() == knob.center().x() and fill.width() > 0
        assert fill.top() == track.top() and fill.height() == track.height()
    finally:
        slide.close()


@pytest.mark.parametrize('value', (-24, -100, -1))
def test_a_negative_value_fills_leftwards_to_the_middle(value):
    slide = slider(-100, 100, value)
    try:
        fill, knob = slide.fill_rect(), slide.knob_rect()
        assert fill.right() == slide.zero_x() and fill.left() == knob.center().x() and fill.width() > 0
    finally:
        slide.close()


def test_zero_has_no_fill_and_a_small_mark():
    slide = slider(-100, 100, 0)
    try:
        assert slide.fill_rect().width() == 0
        tick = slide.tick_rect()
        assert tick.width() == 2 and tick.center().x() == slide.zero_x() and tick.height() > slide.track_rect().height()
        assert slide.knob_rect().center().x() == slide.zero_x()
    finally:
        slide.close()


def test_a_range_that_starts_at_zero_still_fills_from_the_left():
    slide = slider(0, 100, 60)
    try:
        fill, knob, track = slide.fill_rect(), slide.knob_rect(), slide.track_rect()
        assert fill.left() == track.left() and fill.right() == knob.center().x() and slide.tick_rect().isEmpty()
    finally:
        slide.close()


def test_the_knob_is_16_across_on_an_8_tall_track():
    from twobyteasr.studio import edged_controls
    slide = slider(-100, 100, 36)
    try:
        knob, track = slide.knob_rect(), slide.track_rect()
        assert (knob.width(), knob.height()) == (16, 16) == (edged_controls.KNOB, edged_controls.KNOB)
        assert track.height() == 8 == edged_controls.TRACK
        assert abs(knob.center().y() - track.center().y()) <= .5                   # the knob sits on the track
    finally:
        slide.close()


@pytest.mark.parametrize('value', (36, -24))
def test_what_is_drawn_matches_the_fill(value):
    colours = tray_colours()
    slide = slider(-100, 100, value)
    try:
        image = slide.grab().toImage()
        knob, zero, row = slide.knob_rect().center(), slide.zero_x(), slide.track_rect().center().y()
        away = zero - 30 if value > 0 else zero + 30                               # the other side of the mark stays empty
        assert near(pixel(image, (zero + knob.x()) / 2, row), colours.accent)
        assert near(pixel(image, away, row), colours.track)
        assert near(pixel(image, knob.x(), knob.y()), '#ffffff')                   # a white knob
        assert near(pixel(image, knob.x() - 7, knob.y()), colours.accent, 24)      # with a 2 px accent ring
    finally:
        slide.close()


def test_keys_and_dragging_work_as_on_a_plain_slider():
    slide = slider(-100, 100, 0)
    try:
        QTest.keyClick(slide, Qt.Key.Key_Right)
        assert slide.value() == 1
        QTest.keyClick(slide, Qt.Key.Key_Left)
        QTest.keyClick(slide, Qt.Key.Key_Left)
        assert slide.value() == -1
        slide.setValue(0)
        centre = slide.knob_rect().center().toPoint()
        QTest.mousePress(slide, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre)
        assert slide.value() == 0                                                  # pressing the drawn knob does not jump
        QTest.mouseMove(slide, centre + QPoint(40, 0))
        QTest.mouseRelease(slide, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre + QPoint(40, 0))
        travel = slide.track_rect().width() - slide.knob_rect().width()
        assert abs(slide.value() - round(40 / travel * 200)) <= 2
    finally:
        slide.close()


# ---------------------------------------------------------------- the value box
def test_a_value_box_shows_the_sign_and_keeps_the_number():
    from twobyteasr.studio.edged_controls import MINUS, SignedSpinBox
    box = SignedSpinBox()
    box.setRange(-1, 1)
    box.setDecimals(2)
    box.setSingleStep(.01)
    try:
        box.setValue(.36)
        assert box.text() == '+0.36' and box.value() == .36
        box.setValue(-.24)
        assert box.text() == MINUS + '0.24' == '\u22120.24' and box.value() == -.24
        box.setValue(0)
        assert box.text() == '0.00' and box.value() == 0
        box.setValue(-.001)                                                        # rounds to zero: no sign
        assert box.text() == '0.00'
        for typed, value in (('+0.50', .5), (MINUS + '0.30', -.3), ('-0.30', -.3), ('0.12', .12)):
            assert box.validate(typed, len(typed))[0] == QValidator.State.Acceptable, typed
            box.lineEdit().setText(typed)
            box.interpretText()
            assert box.value() == value, typed
        assert box.validate('abc', 3)[0] == QValidator.State.Invalid
    finally:
        box.deleteLater()


def test_a_box_whose_range_starts_at_zero_shows_no_plus():
    from twobyteasr.studio.edged_controls import SignedSpinBox
    box = SignedSpinBox()
    box.setRange(0, 2)
    box.setValue(1)
    assert box.text() == '1.00'
    box.deleteLater()


# ---------------------------------------------------------------- the 调色 page
@pytest.fixture
def grading_panel():
    from twobyteasr.studio import color_grading_ui as grading
    page = SimpleNamespace(project=None, undo_stack=QUndoStack(),
                           timeline=SimpleNamespace(playhead_ms=0, selected_segment_ids=set(), selected_video_clip_id=None))
    tabs = QTabWidget()
    panel = grading.GradingPanel(page)
    tabs.addTab(panel, '调色')
    shown(tabs, 479, 640)
    yield panel
    tabs.hide()
    tabs.deleteLater()
    APP.processEvents()


def test_the_grading_rows_are_centre_sliders_with_signed_boxes(grading_panel):
    from twobyteasr.playback import color_grading_engine as color
    from twobyteasr.studio import color_grading_ui as grading
    from twobyteasr.studio.edged_controls import CentreSlider, SignedSpinBox, centred
    panel = grading_panel
    assert list(panel.basic) == list(color.BASIC)
    for key, (slide, box) in panel.basic.items():
        assert isinstance(slide, CentreSlider) and isinstance(box, SignedSpinBox), key
        assert centred(slide.minimum(), slide.maximum()), key                      # every basic row runs both ways from zero
        assert slide.knob_rect().width() == 16 and slide.track_rect().height() == 8
        assert box.height() == grading.VALUE_HEIGHT == 24
    slide, box = panel.basic['temperature']
    slide.setValue(36)
    assert box.text() == '+0.36' and box.value() == .36 and panel.draft['temperature'] == .36     # written as before
    assert slide.fill_rect().left() == slide.zero_x() and slide.fill_rect().width() > 0
    slide, box = panel.basic['contrast']
    box.setValue(-.24)
    assert slide.value() == -24 and box.text() == '\u22120.24' and panel.draft['contrast'] == -.24
    assert slide.fill_rect().right() == slide.zero_x() and slide.fill_rect().width() > 0
    assert panel.basic['exposure'][1].text() == '0.00' and panel.basic['exposure'][0].fill_rect().width() == 0
    # LUT 强度 runs from 0 to 100: it keeps filling from the left.
    assert isinstance(panel.strength, CentreSlider) and panel.strength.tick_rect().isEmpty()
    assert panel.strength.fill_rect().left() == panel.strength.track_rect().left()
    # 色轮 亮度 boxes: lift and offset run both ways (signed), gamma and gain start at zero (no plus).
    assert all(isinstance(box, SignedSpinBox) for _wheel, box in panel.wheels.values())


def test_a_grading_row_is_27_px_and_its_name_is_bold_14(grading_panel):
    from twobyteasr.studio import color_grading_ui as grading
    panel = grading_panel
    tops = [box.mapTo(panel, QPoint(0, 0)).y() for _slide, box in panel.basic.values()]
    assert {later - earlier for earlier, later in zip(tops, tops[1:])} == {grading.ROW_PITCH} == {27}
    names = [label for label in panel.sections['basic'].body.findChildren(type(panel.target)) if label.objectName() == 'colorRowName']
    assert len(names) == len(panel.basic)
    for label in names:
        label.ensurePolished()
        assert label.font().pixelSize() == 14 and label.font().weight() >= 700, label.text()


def test_each_group_is_a_card_with_no_frame_around_them_all_and_the_buttons_have_a_lower_edge(grading_panel):
    from twobyteasr.studio.edged_controls import EdgedFrame, EdgedPushButton, EdgedToolButton
    panel, colours = grading_panel, tray_colours()
    section = panel.sections['basic']
    image = section.grab().toImage()
    card = section.card_rect()
    middle = int(card.center().x())
    assert near(pixel(image, middle, 0), colours.card_line)                        # the fine edge
    assert near(pixel(image, middle, 4), colours.card)                             # the face
    assert near(pixel(image, middle, card.bottom() + 1), colours.lip)              # the darker lower edge
    # 2026-12-31 (user: a box in a box): the cards stand on the page itself, no tray and no line around them.
    assert colours.ground not in panel.styleSheet() and f'QWidget#colorWorkbench {{background:{colours.window}' in panel.styleSheet()
    assert '#colorTray {background:transparent;border:none' in panel.styleSheet()
    assert QColor(colours.card).lightnessF() != QColor(colours.window).lightnessF()
    for button in (panel.reset_button, panel.adjust_button, panel.lut_import, panel.lut_clear):
        assert isinstance(button, EdgedPushButton) and button.lip_colour == QColor(colours.lip)
    for button in (panel.undo_button, panel.redo_button, panel.pin):
        assert isinstance(button, EdgedToolButton) and button.lip_colour == QColor(colours.lip)
    assert isinstance(panel.scope_seg, EdgedFrame) and isinstance(panel.channel_seg, EdgedFrame)
    # 波形 / 直方图: the chosen segment is filled with the accent, the other is not.
    chosen, other = panel.scope_buttons['wave'], panel.scope_buttons['histogram']
    seg = panel.scope_seg.grab().toImage()
    assert near(pixel(seg, chosen.x() + 8, chosen.geometry().center().y()), colours.accent)
    assert not near(pixel(seg, other.x() + 8, other.geometry().center().y()), colours.accent, 12)
    other.click()
    APP.processEvents()
    seg = panel.scope_seg.grab().toImage()
    assert near(pixel(seg, other.x() + 8, other.geometry().center().y()), colours.accent)


def test_the_track_badge_is_filled_and_hidden_without_a_clip(grading_panel):
    panel = grading_panel
    assert panel.track_badge.objectName() == 'colorTrackBadge' and not panel.track_badge.isVisible()
    assert theme_definition(panel._theme_look[0]).role_colors['primary'] in panel.styleSheet()


def test_the_grading_colours_follow_the_theme(grading_panel, monkeypatch):
    from twobyteasr.design import theme_manager
    panel = grading_panel
    dark = theme_definition('obsidian')
    monkeypatch.setattr(theme_manager, 'theme_key', lambda: 'obsidian')
    panel.apply_theme()
    APP.processEvents()
    colours = tray_colours(dark)
    assert colours != tray_colours(theme_definition('sand'))
    assert panel.basic['temperature'][0].colours == colours and panel.sections['basic'].card_colours == colours
    assert colours.window in panel.styleSheet() and colours.button_line in panel.styleSheet()


def test_a_dragged_row_still_writes_itself_once_with_the_same_number(tiny_project, tmp_path):
    """The new slider and value box only change what is drawn: a change shows first, then writes
    itself to the clip as one undo step, with the number the old controls wrote."""
    from twobyteasr.playback import color_grading_engine as color
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline.studio_edit_sequence import ensure_edit_sequence, sequence_of
    page = SubtitleStudioPage()
    project, _pixels = tiny_project
    page.project = project
    page.project_path = tmp_path / 'sample.2byteproj'
    ensure_edit_sequence(project)
    sequence_of(project).video_track_locked = False
    page.cue_model.set_project(project)
    page.timeline.set_project(project)
    page.timeline.selected_video_track_id = 'v'
    page.timeline.selected_video_clip_id = 'clip'
    page.timeline.selected_segment_ids = {'clip'}
    page.show()
    page.workspace_splitter.show()
    try:
        page.show_tool_panel('color')
        APP.processEvents()
        panel = page._color_panel
        panel.refresh_target()
        assert panel.identity
        steps = page.undo_stack.index()
        slide, box = panel.basic['temperature']
        for value in (12, 24, 36):                                     # a drag: several values, one write
            slide.setValue(value)
            APP.processEvents()
        assert box.text() == '+0.36' and color.GRADE not in page.project.video_tracks[0].clips[0].effects
        QTest.qWait(700)
        assert not panel.commit_timer.isActive(), panel.status.text()
        assert page.undo_stack.index() == steps + 1, panel.status.text()
        assert page.project.video_tracks[0].clips[0].effects[color.GRADE]['temperature'] == .36
        panel.basic['contrast'][1].setValue(-.24)                      # typed into the value box
        QTest.qWait(700)
        written = page.project.video_tracks[0].clips[0].effects[color.GRADE]
        assert page.undo_stack.index() == steps + 2 and written['contrast'] == -.24 and written['temperature'] == .36
        assert panel.basic['contrast'][1].text() == '\u22120.24' and panel.basic['contrast'][0].value() == -24
    finally:
        for name in ('_color_window', '_color_panel'):
            dialog = getattr(page, name, None)
            if dialog:
                dialog.hide()
        page.close_page()
        page.close()
        page.deleteLater()
        APP.processEvents()


# ---------------------------------------------------------------- asset cards
def test_each_kind_has_its_own_tag_colour_in_every_theme():
    from twobyteasr.studio.asset_card_look import KINDS, _together, kind_tints
    sand = theme_definition('sand')
    tints = kind_tints(sand)
    # In 砂色 the tags are the theme's own colours.
    assert tints['sfx'].fill == QColor(sand.zone_colors['content']).name()
    assert tints['bgm'].fill == QColor(sand.zone_colors['ai']).name()
    assert tints['video'].fill == QColor(sand.role_colors['primary']).name()
    assert tints['sticker'].fill == QColor(sand.role_colors['review']).name()
    assert tints['green'].fill == QColor(sand.success).name()
    for key in THEMES:
        tints = kind_tints(theme_definition(key))
        fills = [tints[kind].fill for kind in KINDS]
        for index, first in enumerate(fills):
            assert not any(_together(first, other) for other in fills[index + 1:]), (key, fills)
        for kind in KINDS:
            assert contrast_ratio(tints[kind].text, tints[kind].fill) >= 3, (key, kind, tints[kind])
    assert kind_tints(theme_definition('obsidian'))['sfx'].fill != kind_tints(sand)['sfx'].fill


def painted_card(colours, **state):
    from twobyteasr.studio.asset_card_look import paint_card
    image = QImage(160, 120, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(colours.ground))
    painter = QPainter(image)
    paint_card(painter, QRectF(10, 10, 140, 100), colours, **state)
    painter.end()
    return image


@pytest.mark.parametrize('theme', ('sand', 'obsidian', 'bunny_day'))
def test_a_card_has_a_fine_edge_a_lower_edge_and_an_accent_edge_when_chosen(theme):
    from twobyteasr.studio.asset_card_look import card_edge
    colours = tray_colours(theme_definition(theme))
    image = painted_card(colours)
    assert near(pixel(image, 80, 10), colours.card_line)                           # the top edge
    assert near(pixel(image, 80, 60), colours.card)                                # the face
    assert near(pixel(image, 80, 110), colours.lip) and near(pixel(image, 80, 111), colours.lip)   # 2 px under it
    assert near(pixel(image, 80, 112), colours.ground)
    assert near(pixel(image, 4, 60), colours.ground)                               # nothing is drawn outside the card
    chosen = painted_card(colours, selected=True)
    assert near(pixel(chosen, 80, 9), colours.accent) and near(pixel(chosen, 9, 60), colours.accent)
    assert near(pixel(chosen, 80, 60), colours.card)
    assert card_edge(colours, selected=True) == colours.accent != card_edge(colours) == colours.card_line
    assert card_edge(colours, hovered=True) == colours.button_line


@pytest.fixture
def vault_grid(tmp_path):
    from twobyteasr.studio.asset_vault_grid import VaultGrid, VaultModel, VaultPictures
    from twobyteasr.studio.local_asset_vault import AssetVault
    root = tmp_path / '素材'
    (root / '音效').mkdir(parents=True)
    (root / '图片').mkdir()
    for name in ('叮.wav', '咚.wav', '哒.wav'):
        (root / '音效' / name).touch()
    (root / '图片' / '背景.png').touch()
    vault = AssetVault(tmp_path / 'vault.db')
    vault.mount(root)
    pictures = VaultPictures(vault)
    pictures.want = lambda rows: None                       # no FFmpeg in a test: cards keep their glyph
    grid = VaultGrid(pictures)
    model = VaultModel(vault)
    grid.setModel(model)
    model.load()
    shown(grid, 460, 420)
    yield grid
    grid.close()
    grid.deleteLater()
    pictures.close()
    APP.processEvents()


def card_of(view, kind):
    from twobyteasr.studio.asset_vault_grid import ROLE
    from twobyteasr.studio.media_pool_view import card_frame
    model = view.model()
    index = next(model.index(row, 0) for row in range(model.rowCount()) if model.index(row, 0).data(ROLE)['kind'] == kind)
    return index, *card_frame(view.visualRect(index))


def test_library_cards_stand_on_a_darker_tray(vault_grid, monkeypatch):
    from twobyteasr.design.theme_manager import theme_key
    from twobyteasr.studio import asset_vault_grid
    from twobyteasr.studio.asset_card_look import kind_tints
    grid = vault_grid
    theme = theme_definition(theme_key())
    colours, tints = tray_colours(theme), kind_tints(theme)
    assert colours.ground in grid.styleSheet() and colours.tray_line in grid.styleSheet()
    image = grid.viewport().grab().toImage()
    index, card, picture = card_of(grid, 'sfx')
    assert near(pixel(image, card.center().x(), card.top()), colours.card_line)
    assert near(pixel(image, card.right() - 5, card.bottom() - 5), colours.card)
    assert near(pixel(image, card.center().x(), card.bottom()), colours.lip)
    assert near(pixel(image, card.left() - 2, card.center().y()), colours.ground)              # the tray between cards
    assert near(pixel(image, picture.left() + 12, picture.bottom() - 8), colours.picture)      # a sound: near-black ground
    assert near(pixel(image, picture.left() + 6, picture.top() + 13), tints['sfx'].fill)       # 音效 in its own colour
    _index, _card, still = card_of(grid, 'image')
    assert near(pixel(image, still.left() + 12, still.bottom() - 8), theme.input_surface)      # a still keeps a light plate
    assert near(pixel(image, still.left() + 6, still.top() + 13), tints['image'].fill)
    assert tints['image'].fill != tints['sfx'].fill
    grid.setCurrentIndex(index)
    APP.processEvents()
    image = grid.viewport().grab().toImage()
    assert near(pixel(image, card.center().x(), card.top() - 1), colours.accent)               # the chosen card's edge
    # Another theme: the same card in that theme's colours.
    monkeypatch.setattr(asset_vault_grid, 'theme_key', lambda: 'obsidian')
    dark = tray_colours(theme_definition('obsidian'))
    grid.clearSelection()
    grid.viewport().update()
    APP.processEvents()
    image = grid.viewport().grab().toImage()
    assert dark.card != colours.card and near(pixel(image, card.right() - 5, card.bottom() - 5), dark.card)


def test_the_pool_page_uses_the_same_card_and_tray(tmp_path):
    from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject
    from twobyteasr.studio.media_pool_view import card_frame
    from twobyteasr.studio.source_media_cache import SourceWaveCache
    from twobyteasr.studio.studio_media_pool_ui import StudioMediaPoolPanel
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / 'main.mp4'), duration_ms=60000))
    project.validate()
    project.media_pool = [MediaAsset(asset_id=f'a{i}', canonical_source=str(tmp_path / f'clip-{i}.wav'), duration_ms=10000)
                          for i in range(4)]
    page = QWidget()
    page.project = project
    page.undo_stack = QUndoStack(page)
    cache = SourceWaveCache(page)
    page.source_monitor = SimpleNamespace(wave_cache=cache, asset_id='', project=None, asset=None, refresh_targets=lambda: None)
    panel = StudioMediaPoolPanel(page)
    page.media_pool_panel = panel
    try:
        panel.refresh()
        page.resize(1300, 800)
        page.show()
        panel.show()
        for _ in range(3):
            APP.processEvents()
        view, colours = panel.assets, tray_colours()
        assert colours.ground in view.styleSheet()
        image = view.viewport().grab().toImage()
        card, picture = card_frame(view.visualRect(view.model().index(0, 0)))
        assert near(pixel(image, card.center().x(), card.top()), colours.card_line)
        assert near(pixel(image, card.right() - 5, card.bottom() - 5), colours.card)
        assert near(pixel(image, card.center().x(), card.bottom()), colours.lip)
        assert near(pixel(image, card.left() - 2, card.center().y()), colours.ground)
    finally:
        panel.shutdown()
        cache.close()
        page.close()
        page.deleteLater()
        APP.processEvents()


def test_the_library_search_row_has_edged_buttons(tmp_path):
    from twobyteasr.studio.asset_vault_ui import VaultPanel
    from twobyteasr.studio.edged_controls import LIP, EdgedToolButton
    from twobyteasr.studio.local_asset_vault import AssetVault
    vault = AssetVault(tmp_path / 'vault.db')
    page = QWidget()
    panel = VaultPanel(page, vault=vault)
    try:
        shown(panel, 479, 560)
        colours = tray_colours()
        buttons = (panel.favorite_button, panel.filter_button, panel.folder_button)
        for button in buttons:
            assert isinstance(button, EdgedToolButton) and button.lip_colour == QColor(colours.lip)
            assert (button.width(), button.height()) == (36, 36 + LIP)
            assert button.lip_rect() == QRectF(0, LIP, 36, 36)
        assert panel.query.height() == 36 and colours.button_line in panel.styleSheet()
        panel.grid.setFocus()                                   # a focused field's edge is the accent
        APP.processEvents()
        image = panel.grab().toImage()
        box = panel.filter_button.geometry()
        assert near(pixel(image, box.center().x(), box.top()), colours.button_line)            # the fine edge
        assert near(pixel(image, box.left() + 5, box.center().y()), colours.button)             # the face
        assert near(pixel(image, box.center().x(), box.bottom()), colours.lip)                  # the darker lower edge
        field = panel.query.geometry()
        assert near(pixel(image, field.center().x(), field.top()), colours.button_line)
    finally:
        panel.shutdown()
        panel.close()
        panel.deleteLater()
        page.deleteLater()
        APP.processEvents()
