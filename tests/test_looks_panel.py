"""Looks on the 调色 page: they are kept beside the grade, with one undo step per choice."""
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import color_grading_engine as color, looks_catalog, looks_engine as looks

from .studio_layers import planted, add_adjustment, select, studio
from .test_w2e_object_mask_and_tracking import await_gui


@pytest.fixture
def opened(tmp_path, monkeypatch):
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    monkeypatch.setattr(looks_catalog, 'user_library_path', lambda: tmp_path/'custom_looks.json')
    with studio(tmp_path, monkeypatch) as page:
        track = page.project.video_tracks[0]
        select(page, track, track.clips[0])
        show_tool_panel(page, 'color')
        await_gui(lambda: page._color_panel.isVisible() and page._color_panel.identity)
        yield page, page._color_panel


def effects_of(page):
    return page.project.video_tracks[0].clips[0].effects


def click(grid, look_id):
    grid.scrollTo(grid.index_of(look_id))
    QApplication.processEvents()
    QTest.mouseClick(grid.viewport(), Qt.LeftButton, pos=grid.visualRect(grid.index_of(look_id)).center())


def settled(panel, page, steps):
    await_gui(lambda: page.undo_stack.count() == steps and not panel.commit_timer.isActive())


def test_choosing_a_look_is_one_step_and_leaves_the_grade_alone(opened):
    page, panel = opened
    panel.basic['exposure'][1].setValue(.4)
    settled(panel, page, 1)
    section = panel.looks
    click(section.grid, 'desert')
    assert page._video_effects_preview_overrides[panel.identity[2]][looks.KEY]['preset'] == 'desert', 'seen at once'
    settled(panel, page, 2)
    assert effects_of(page)[looks.KEY] == looks_catalog.spec_of('desert')
    assert effects_of(page)[color.GRADE] == dict(version=1, exposure=.4)
    assert panel.sections['looks'].summary_text() == '荒漠公路 · 100%' and section.grid.current == 'desert'
    page.undo_stack.undo()
    await_gui(lambda: section.grid.current == 'none')
    assert looks.KEY not in effects_of(page) and panel.draft['exposure'] == .4


def test_the_strength_is_written_once_per_drag(opened):
    page, panel = opened
    section = panel.looks
    assert not section.strength.isEnabled()
    click(section.grid, 'desert')
    settled(panel, page, 1)
    for value in (80, 60, 45):
        section.strength.setValue(value)
    assert page._video_effects_preview_overrides[panel.identity[2]][looks.KEY]['strength'] == .45
    settled(panel, page, 2)
    assert effects_of(page)[looks.KEY]['strength'] == .45 and panel.sections['looks'].summary_text() == '荒漠公路 · 45%'
    panel.basic['contrast'][1].setValue(.1)          # a change of the grade keeps the look
    settled(panel, page, 3)
    assert effects_of(page)[looks.KEY]['strength'] == .45 and section.strength.isEnabled()
    click(section.grid, 'noir')                       # the next look starts at its own strength
    settled(panel, page, 4)
    assert effects_of(page)[looks.KEY]['strength'] == 1.


def test_the_original_takes_the_look_away_and_the_eye_only_hides_it(opened):
    page, panel = opened
    section = panel.looks
    click(section.grid, 'desert')
    settled(panel, page, 1)
    section.eye.click()
    settled(panel, page, 2)
    assert effects_of(page)[looks.KEY]['on'] is False and section.grid.current == 'desert'
    assert '已隐藏' in panel.sections['looks'].summary_text()
    section.eye.click()
    settled(panel, page, 3)
    assert 'on' not in effects_of(page)[looks.KEY]
    click(section.grid, 'none')
    settled(panel, page, 4)
    assert looks.KEY not in effects_of(page) and not section.strength.isEnabled()


def test_the_list_can_be_narrowed_and_stars_are_kept(opened):
    page, panel = opened
    section = panel.looks
    assert section.grid.ids() == ['none', *(look.id for look in looks_catalog.LOOKS)]
    section.choose_group('mono')
    assert set(section.grid.ids()) == {'none', *(look.id for look in looks_catalog.LOOKS if look.category == 'mono')}
    QTest.mouseClick(section.grid.viewport(), Qt.LeftButton, pos=section.grid.star_rect(section.grid.index_of('noir')).center().toPoint())
    assert page.undo_stack.count() == 0, 'a star changes nothing in the project'
    section.choose_group('favourites')
    assert section.grid.ids() == ['none', 'noir']
    click(section.grid, 'noir')
    settled(panel, page, 1)
    section.choose_group('recent')
    assert section.grid.ids() == ['none', 'noir']
    assert looks_catalog.Library().favourites == ['noir']


def test_the_thumbnails_show_the_clips_own_frame_with_each_look(opened):
    page, panel = opened
    grid = panel.looks.grid
    await_gui(lambda: len(grid.thumbs) == len(looks_catalog.LOOKS)+1, seconds=20)

    def mean(look_id):
        image = grid.thumbs[look_id].toImage()
        return np.array([image.pixelColor(x, y).getRgb()[:3] for x in range(4, image.width(), 9) for y in range(4, image.height(), 9)], int)
    original = mean('none')
    assert np.ptp(original, axis=1).mean() > 30 > np.ptp(mean('noir'), axis=1).mean()
    before = grid.thumbs['none'].cacheKey()
    panel.basic['exposure'][1].setValue(-2.)
    await_gui(lambda: grid.thumbs['none'].cacheKey() != before and mean('none').mean() < original.mean()*.6, seconds=20)


def test_an_adjustment_layers_thumbnails_show_the_picture_below_it(opened):
    page, panel = opened
    add_adjustment(page)
    await_gui(lambda: panel.identity and panel.identity[2] != page.project.video_tracks[0].clips[0].id)
    panel.looks.grid.thumbs.clear()
    panel.last = None
    await_gui(lambda: len(panel.looks.grid.thumbs) > 5, seconds=20)
    image = panel.looks.grid.thumbs['none'].toImage()
    assert image.pixelColor(image.width()-6, image.height()//2).red() > 120, 'the film, not an empty layer'


def test_reset_and_moving_to_an_adjustment_layer_take_the_look_along(opened):
    page, panel = opened
    click(panel.looks.grid, 'desert')
    settled(panel, page, 1)
    panel.apply('adjustment')
    carrier = page.project.video_tracks[-1].clips[0]
    assert carrier.effects[looks.KEY]['preset'] == 'desert' and looks.KEY not in effects_of(page)
    page.undo_stack.undo()
    await_gui(lambda: panel.looks.grid.current == 'desert')
    panel.reset_draft()
    assert looks.KEY not in effects_of(page)


def test_a_look_this_version_cannot_read_is_kept_until_another_is_chosen(opened):
    page, panel = opened
    clip = page.project.video_tracks[0].clips[0]
    clip.effects[looks.KEY] = dict(version=9, secret=1)
    panel.identity = None
    panel.refresh_target()
    assert not panel.looks.strength.isEnabled()
    panel.basic['exposure'][1].setValue(.2)
    settled(panel, page, 1)
    assert effects_of(page)[looks.KEY] == dict(version=9, secret=1)
    planted(page)


def test_the_button_opens_the_studio_for_this_clip(opened, monkeypatch):
    page, panel = opened
    from twobyteasr.studio import looks_studio_dialog
    asked = []
    monkeypatch.setattr(looks_studio_dialog, 'open_looks_studio', lambda page: asked.append(page))
    assert panel.looks.open_button.isVisible() and panel.looks.open_button.text() == '打开 Looks 工作室'
    panel.looks.open_button.click()
    assert asked == [page]
