"""收藏与自定义卡片 (2026-12-09): the star, the ★ 收藏 filter, the user's own names and pictures."""
import json

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QMenu

from twobyteasr.caption_style import motion_card_prefs as card_prefs
from twobyteasr.caption_style.motion_card_prefs import EVERY_CARD, CardPrefs, add_menu_items

from .test_w2e_object_mask_and_tracking import movie, studio_masks, await_gui  # noqa: F401  (fixtures)

app = QApplication.instance() or QApplication([])


def test_the_choices_survive_a_restart_and_odd_files_mean_none(tmp_path):
    store = CardPrefs(tmp_path)
    store.set_favourite('effect/vhs')
    store.customise('caption/entry/jelly_in', alias='果冻', sample_text='你好世界',
                    background=dict(mode='color', color='#123456'))
    again = CardPrefs(tmp_path)                                   # a restart reads the same files
    assert again.is_favourite('effect/vhs') and not again.is_favourite('effect/bloom')
    assert again.alias('caption/entry/jelly_in') == '果冻' and again.sample_text('caption/entry/jelly_in') == '你好世界'
    assert again.background('caption/entry/jelly_in') == dict(mode='color', color='#123456')
    assert again.background('effect/vhs') == dict(mode='video') and again.sample_text('effect/vhs') == '字幕动效'
    assert again.background_picture('caption/entry/jelly_in').pixelColor(3, 3) == QColor('#123456')
    assert again.background_picture('effect/vhs') is None         # the video's own picture
    # One background for every card; a card's own still wins.
    again.customise('effect/vhs', background=dict(mode='color', color='#00ff00'), everywhere=True)
    third = CardPrefs(tmp_path)
    assert third.background('transition/spin_3d')['color'] == '#00ff00'
    assert third.background('caption/entry/jelly_in')['color'] == '#123456'
    assert third.matches('caption/entry/jelly_in', '果') and not third.matches('caption/entry/jelly_in', '')
    third.reset('caption/entry/jelly_in')                           # 恢复默认: the star stays
    assert third.alias('caption/entry/jelly_in') == '' and third.background('caption/entry/jelly_in')['color'] == '#00ff00'
    third.reset_everywhere()
    assert third.background('transition/spin_3d') == dict(mode='video')
    assert json.loads((tmp_path / 'motion_favorites.json').read_text('utf-8'))['favourites'] == ['effect/vhs']
    (tmp_path / 'motion_card_prefs.json').write_text('not json', 'utf-8')
    (tmp_path / 'motion_favorites.json').write_text('{"favourites": [1, null, "effect/vhs"]}', 'utf-8')
    broken = CardPrefs(tmp_path)
    assert broken.favourites == {'effect/vhs'} and broken.cards == {}


def test_the_menu_offers_star_customise_and_reset(tmp_path):
    store = CardPrefs(tmp_path)
    original = card_prefs._PREFS[:]
    card_prefs._PREFS[:] = [store]
    menu = QMenu()
    try:
        add_menu_items(menu, 'effect/vhs', 'VHS 磁带')
        titles = [action.text() for action in menu.actions() if not action.isSeparator()]
        assert titles[0] == '★ 收藏' and '自定义卡片…' in titles and '恢复默认' in titles
        menu.actions()[0].trigger()
        assert store.is_favourite('effect/vhs')
        shown = []

        def drive(dialog):
            from PySide6.QtWidgets import QLineEdit
            dialog.findChild(QLineEdit, 'card_alias').setText('我的磁带')
            shown.append(dialog)
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, dialog.accept)
        assert card_prefs.customise_card(None, 'effect/vhs', 'VHS 磁带', after=drive)
        assert store.alias('effect/vhs') == '我的磁带' and store.background('effect/vhs') == dict(mode='video')
        assert 'background' not in store.own('effect/vhs')          # still follows every card's choice
    finally:
        card_prefs._PREFS[:] = original
        menu.deleteLater()


@pytest.fixture
def prefs_store(tmp_path, monkeypatch):
    store = CardPrefs(tmp_path / 'prefs')
    monkeypatch.setattr(card_prefs, '_PREFS', [store])
    return store


def _click(widget, point):
    from PySide6.QtTest import QTest
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)


def test_effect_cards_star_filter_and_find_the_users_own_name(prefs_store, studio_masks):
    from twobyteasr.design.card_grid import star_rect
    from twobyteasr.studio.effects_library_ui import NAME_ROLE, ROLE, _picture_rect
    from twobyteasr.studio.tool_panel_pages import show_effects_library
    page, _control = studio_masks
    library = show_effects_library(page)
    await_gui(lambda: library.cards.count() > 5)
    item = next(library.cards.item(row) for row in range(library.cards.count()) if library.cards.item(row).data(ROLE) == 'vhs')
    library.cards.scrollToItem(item)
    steps = page.undo_stack.count()
    star = star_rect(_picture_rect(library.cards, library.cards.visualItemRect(item))).center().toPoint()
    _click(library.cards.viewport(), star)
    assert prefs_store.is_favourite('effect/vhs')
    assert page.undo_stack.count() == steps                          # the star never adds the effect
    library.favourite_button.click()
    assert [library.cards.item(row).data(ROLE) for row in range(library.cards.count())] == ['vhs']
    prefs_store.customise('effect/vhs', alias='我的磁带')
    assert library.cards.item(0).data(NAME_ROLE) == '我的磁带'
    library.favourite_button.click()
    library.query.setText('我的磁带')                                 # the user's own name finds the card
    assert 'vhs' in [library.cards.item(row).data(ROLE) for row in range(library.cards.count())]
    library.query.setText('')
    _click(library.cards.viewport(), star_rect(_picture_rect(
        library.cards, library.cards.visualItemRect(library.cards.item(
            next(r for r in range(library.cards.count()) if library.cards.item(r).data(ROLE) == 'vhs'))))).center().toPoint())
    assert not prefs_store.is_favourite('effect/vhs')


def test_caption_cards_star_filter_and_play_the_users_words(prefs_store, studio_masks):
    from twobyteasr.design.card_grid import star_rect
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    page, _control = studio_masks
    show_tool_panel(page, 'motion')
    inspector = page.motion_inspector
    tiles = inspector.cards
    stage = inspector.stages[inspector.tabs.currentIndex()]
    shown = [tile for (tile_stage, _key), tile in tiles.items() if tile_stage == stage]
    tile = shown[1]
    chosen = inspector.selected(stage)
    from PySide6.QtCore import QRectF
    _click(tile, star_rect(QRectF(tile.preview.geometry())).center().toPoint())
    assert prefs_store.is_favourite(tile.card_key) and inspector.selected(stage) == chosen   # not applied
    inspector.favourite_chips[stage].click()
    visible = [t for t in shown if not t.isHidden()]
    assert visible == [tile] and inspector.empty_notes[stage].isHidden()
    prefs_store.customise(tile.card_key, alias='我的入场', sample_text='兔白你好',
                          background=dict(mode='color', color='#204080'))
    assert tile.caption.text() == '我的入场' and tile._sample_text == '兔白你好'
    assert tile.backdrop_generation[0] == 'own'
    prefs_store.set_favourite(tile.card_key, False)
    assert tile.isHidden() and not inspector.empty_notes[stage].isHidden()
    inspector.favourite_chips[stage].click()
    assert not tile.isHidden()
    prefs_store.customise('effect/vhs', background=dict(mode='color', color='#00ff00'), everywhere=True)
    other = shown[2]
    assert other.backdrop_generation == ('own', 'color', '#00ff00')
    assert tile.backdrop_generation == ('own', 'color', '#204080')   # its own choice wins
    assert EVERY_CARD in prefs_store.cards
