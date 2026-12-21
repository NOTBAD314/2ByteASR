"""工具面板 B (2026-12-20): plates with the caption inside, no white boxes."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QVBoxLayout, QWidget

from twobyteasr.caption_style.style_tiles import StepCell, StyleCell
from twobyteasr.design.soft_qss import tile_tokens
from twobyteasr.design.ui_theme import THEMES, contrast_ratio
from twobyteasr.studio.studio_widgets import ScrubSpinBox


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("key", sorted(THEMES))
def test_plates_show_on_the_panel_and_their_words_are_readable(key):
    theme = THEMES[key]
    tiles = tile_tokens(theme)
    assert contrast_ratio(tiles.plate, theme.panel) >= 1.06, key
    for ink, paper in ((theme.text, tiles.plate), (theme.text_secondary, tiles.plate), (theme.text, tiles.well),
                       (tiles.soft_text, tiles.soft)):
        assert contrast_ratio(ink, paper) >= 4.5, (key, ink, paper, round(contrast_ratio(ink, paper), 2))


def test_a_list_opens_under_the_whole_plate_from_a_click_on_its_caption(app):
    host = QWidget()
    column = QVBoxLayout(host)
    combo = QComboBox()
    combo.addItems(["2Byte 默认", "电影感"])
    cell = StyleCell("预设", combo)
    column.addWidget(cell)
    host.resize(360, 120)
    host.show()
    app.processEvents()
    assert combo.popup_anchor is cell
    opened = []
    combo.showPopup = lambda: opened.append(True)
    caption = cell.findChild(QLabel, "softCaption")
    spot = caption.mapTo(cell, QPoint(3, 3))
    QTest.mousePress(cell, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
    assert not opened  # opened on the press, the release would close it again
    QTest.mouseRelease(cell, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
    assert opened
    host.deleteLater()


def test_the_list_is_as_wide_as_the_plate(app, monkeypatch):
    from twobyteasr.design import combo_popup

    seen = []
    original = combo_popup.below_rect
    monkeypatch.setattr(combo_popup, "below_rect",
                        lambda anchor, width, *rest: seen.append((anchor, width)) or original(anchor, width, *rest))
    plate, combo = QWidget(), QComboBox()
    plate.resize(300, 54)
    combo.popup_anchor = plate
    combo.addItems(["原文", "译文"])
    combo.resize(80, 22)
    combo_popup.prepare_combo(combo)
    combo_popup.place_native_popup(combo.view().window())
    assert seen and seen[-1][0] is plate and seen[-1][1] >= 300
    combo.deleteLater()
    plate.deleteLater()


def test_minus_and_plus_step_the_number(app):
    spin = ScrubSpinBox()
    spin.setRange(10, 200)
    spin.setValue(56)
    cell = StepCell("字号", spin)
    cell.resize(200, 54)
    cell.show()
    app.processEvents()
    QTest.mouseClick(cell.plus, Qt.MouseButton.LeftButton)
    QTest.mouseClick(cell.plus, Qt.MouseButton.LeftButton)
    QTest.mouseClick(cell.minus, Qt.MouseButton.LeftButton)
    assert spin.value() == 57
    assert cell.plus.accessibleName() and cell.minus.accessibleName()
    cell.deleteLater()


def test_a_chinese_word_that_is_also_a_japanese_translation_stays_itself():
    # ja translates 个字 as 文字; the 文字 heading of the 样式 tab then said 个字
    # (and 更新 became 刷新, 画面 became 界面).
    from twobyteasr import i18n, i18n_widgets

    reverse = i18n_widgets._reverse_translations()
    for word in ("文字", "更新", "画面", "字幕", "工程", "公式"):
        assert reverse.get(word, word) == word
    assert not set(reverse) & set(i18n._KNOWN_KEYS)


def test_latin_font_offers_the_way_back_only_while_one_is_set(tmp_path, monkeypatch):
    from tests.test_studio_background_toggle import _shown_style_tab
    from tests.test_studio_style_controller import _finish, _page

    application, page = _page(tmp_path, monkeypatch)
    _shown_style_tab(page, application)
    controller = page.style_controller
    controller._show_latin_font("")
    assert page.style_font_latin_reset.isHidden()
    controller._show_latin_font("Arial")
    assert not page.style_font_latin_reset.isHidden()
    _finish(page)
