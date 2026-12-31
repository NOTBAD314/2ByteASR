"""The appearance picker: grouped theme cards and the window they are in (2026-12-20); plus the
theme-following ink and score bars the 2026-10-14 cards exposed."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import re

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtCore import QRectF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.design.ui_theme import THEME_COLLECTIONS, THEMES, contrast_ratio


@pytest.fixture
def app(tmp_path, monkeypatch):
    instance = QApplication.instance() or QApplication([])
    from twobyteasr.design import theme_manager
    monkeypatch.setattr(theme_manager, "_settings",
                        lambda: QSettings(str(tmp_path / "theme.ini"), QSettings.Format.IniFormat))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    theme_manager.save_theme_key("grape")
    return instance


def _dialog(tmp_path):
    from twobyteasr.app.application_settings_ui import ApplicationSettingsDialog
    return ApplicationSettingsDialog(None, {}, tmp_path, browse=lambda *a: None, clear_recent=lambda: None,
                                     reset_layout=None)


def test_gallery_groups_every_theme_and_selects_the_active_one(app):
    from twobyteasr.design.theme_gallery import ThemeGallery
    gallery = ThemeGallery("frost")
    assert gallery.count() == len(THEMES)
    assert gallery.currentData() == "frost" and gallery.currentText() == "银白 / 蓝"
    assert [name for name, *_ in gallery._sections] == [name for name, _ in THEME_COLLECTIONS]
    assert [len(cards) for *_rest, cards in gallery._sections] == [3, 2, 11, 15]
    for name, header, cards in gallery._sections:
        assert header.text() and all(card.theme.collection == name for card in cards)
    assert sum(card.isChecked() for card in gallery._cards) == 1
    gallery.setCurrentIndex(gallery.findData("obsidian"))
    assert gallery.currentData() == "obsidian"
    assert gallery.card("frost").isChecked() is False
    gallery.deleteLater()


def test_gallery_reflows_columns_and_cards_fit_their_text(app):
    from twobyteasr.design.theme_gallery import ThemeGallery
    gallery = ThemeGallery("grape")
    gallery.resize(760, 800)
    gallery.show()
    app.processEvents()
    assert gallery._columns == 5
    tops = {gallery.card(key).y() for key in ("bunny_day", "bunny_night", "bunny_ear", "old_plum", "grape_red")}
    assert len(tops) == 1 and gallery.card("grape_red").geometry().right() < gallery.width()
    gallery.resize(380, 800)
    app.processEvents()
    assert gallery._columns <= 2
    places = [(card.x(), card.y()) for card in gallery._cards]
    assert len(set(places)) == len(places)
    card = gallery.card("frost")
    assert card.sizeHint().height() >= card._preview_height() + card._text_height()
    gallery.close()


def _wait(app, done=lambda: False, seconds=4.0):
    import time
    end = time.monotonic() + seconds
    while time.monotonic() < end and not done():
        app.processEvents()


def test_a_click_changes_the_theme_at_once_and_it_stays(app, tmp_path):
    from twobyteasr.app.theme_picker import ThemePicker
    from twobyteasr.design import theme_manager
    picker = ThemePicker()
    picker.show()
    QTest.mouseClick(picker.gallery.card("bunny_night"), Qt.MouseButton.LeftButton)
    _wait(app, lambda: THEMES["bunny_night"].surface in picker.root.styleSheet())
    assert theme_manager.theme_key() == "bunny_night" and picker.gallery.card("bunny_night").isChecked()
    assert THEMES["bunny_night"].surface in picker.root.styleSheet()
    picker.reject()
    assert theme_manager.theme_key() == "bunny_night"
    picker.deleteLater()


def test_the_settings_window_shows_the_theme_and_switches_the_decoration_at_once(app, tmp_path):
    from twobyteasr.design import theme_manager
    dialog = _dialog(tmp_path)
    assert dialog.theme_now.currentText() == "深紫 / 莓红" and theme_manager.theme_decorated()
    dialog._saved_values = ()
    dialog.theme_decoration.setCurrentIndex(1)
    _wait(app, lambda: app._applied_decoration is False)
    assert not app._applied_decoration and not theme_manager.theme_decorated() and not dialog._values()      # nothing left to save
    dialog.theme_decoration.setCurrentIndex(0)
    _wait(app, lambda: app._applied_decoration)
    assert app._applied_decoration and theme_manager.theme_decorated()
    dialog.done(0)
    dialog.deleteLater()


def test_the_own_picture_is_a_theme_of_its_own(app, tmp_path, monkeypatch):
    from twobyteasr.app.theme_picker import ThemePicker
    from twobyteasr.design import picture_theme, theme_manager
    monkeypatch.setattr(picture_theme, "folder", lambda: tmp_path / "appearance")
    image = QImage(640, 400, QImage.Format.Format_RGB32)
    image.fill(0x7a3f86)
    image.save(str(tmp_path / "mine.png"))
    picker = ThemePicker()
    picker.show()
    assert picker.panel.details.isHidden() and picker.panel.use_button.isHidden()
    picker.panel.take(str(tmp_path / "words.png"))
    assert picker.panel.problem.text() and picker.panel.choice is None
    picker.panel.take(str(tmp_path / "mine.png"))
    assert not picker.panel.state.isHidden()
    _wait(app, lambda: theme_manager.theme_key() == picker.panel.choice.key)
    key = theme_manager.theme_key()
    assert key == picker.panel.choice.key and picker.gallery.currentIndex() == -1 and not picker.panel.state.isHidden()
    picker.panel.sliders["brightness"].setValue(90)
    _wait(app, lambda: theme_manager.theme_key() != key)
    assert theme_manager.theme_key() != key and THEMES[theme_manager.theme_key()].is_light
    QTest.mouseClick(picker.gallery.card("matcha"), Qt.MouseButton.LeftButton)
    assert not picker.panel.use_button.isHidden()                 # shown at once, before the app has changed over
    _wait(app, lambda: theme_manager.theme_key() == "matcha" and not picker.panel.use_button.isHidden())
    assert theme_manager.theme_key() == "matcha" and not picker.panel.use_button.isHidden()
    picker.panel.use_button.click()
    _wait(app, lambda: picture_theme.is_picture_theme(theme_manager.theme_key()))
    assert picture_theme.is_picture_theme(theme_manager.theme_key())
    picker.accept()
    picker.deleteLater()
    _wait(app, seconds=0.2)
    theme_manager.apply_theme("grape", app)
    for name in list(picture_theme._choices):
        THEMES.pop(name)
    picture_theme._choices.clear()


def test_arrow_keys_move_focus_without_switching_themes(app, tmp_path):
    from twobyteasr.design import theme_manager
    from twobyteasr.design.theme_gallery import ThemeGallery
    chosen = []
    gallery = ThemeGallery("frost")
    gallery.themeChosen.connect(chosen.append)
    gallery.show()
    app.processEvents()
    first = gallery._cards[0]
    first.setFocus()
    QTest.keyClick(first, Qt.Key.Key_Right)
    assert gallery._cards[1].hasFocus() or not gallery.isActiveWindow()
    assert chosen == [] and gallery.currentData() == "frost"
    QTest.keyClick(gallery._cards[1], Qt.Key.Key_Space)
    assert chosen == [gallery._cards[1].theme.key]
    gallery.close()
    assert theme_manager.theme_key() == "grape"  # the bare gallery never applies themes itself


def test_miniature_paints_each_theme_distinctly(app):
    from twobyteasr.design.theme_gallery import paint_theme_miniature
    samples = set()
    for theme in THEMES.values():
        image = QImage(180, 110, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        paint_theme_miniature(painter, QRectF(0, 0, 180, 110), theme)
        painter.end()
        samples.add(tuple(image.pixelColor(x, y).name() for x, y in ((90, 60), (20, 40), (100, 5))))
    assert len(samples) == len(THEMES)


def test_white_text_on_accent_or_status_fill_takes_the_theme_ink():
    from twobyteasr.design.main_ui_theme import APP_QSS
    from twobyteasr.design.qss_retheme import retheme_qss
    for key in ("obsidian", "graphite", "contrast", "slate", "neon"):
        theme = THEMES[key]
        qss = retheme_qss(APP_QSS, theme)
        for body in re.findall(r"\{([^{}]*)\}", qss):
            fills = set(re.findall(r"(?<![-\w])background(?:-color)?:\s*(#[0-9a-fA-F]{6})", body))
            if fills & {theme.accent, theme.accent_hover, theme.accent_pressed}:
                assert not re.search(r"(?<![-\w])color:\s*(#ffffff|white)\b", body), (key, body[:120])
    warm = retheme_qss(APP_QSS, THEMES["warm"])
    # Light themes keep white on their dark accents. 2026-12-23: counts the text itself; the old count of every
    # white in the sheet was mostly the white grounds of dropdowns, which are gone on purpose.
    assert len(re.findall(r"(?<![-\w])color:\s*(?:#ffffff|white)\b", warm)) >= 3


def test_workshop_score_bars_follow_the_theme(monkeypatch):
    from twobyteasr.local_models import model_workshop
    from twobyteasr.design import theme_manager
    for key, theme in THEMES.items():
        monkeypatch.setattr(theme_manager, "theme_key", lambda key=key: key)
        track, low, mid, high = model_workshop._score_palette()
        assert contrast_ratio(track, theme.surface) < 4.0  # a groove, never the old ~13:1 beige stripe
        assert contrast_ratio(high, track) >= 1.6 and contrast_ratio(low, track) >= 1.4, key


def test_gallery_follows_language_switch(app, monkeypatch):
    from twobyteasr import i18n
    from twobyteasr.design.theme_gallery import ThemeGallery
    gallery = ThemeGallery("obsidian")
    assert gallery.currentText() == "黑 / 黄"
    for language, name, family in (("en", "Black / Yellow", "Classics"), ("ja", "ブラック / イエロー", "クラシック"),
                                   ("ko", "검정 / 노랑", "클래식"), ("zh-Hant", "黑 / 黃", "經典配色")):
        monkeypatch.setattr(i18n, "current_language", lambda language=language: language)
        gallery.retranslate_ui()
        assert gallery.currentText() == name
        assert gallery.card("obsidian").text() == name == gallery.card("obsidian").accessibleName()
        assert any(header.text() == family for _name, header, _cards in gallery._sections)
    assert gallery.card("midnight").text() == "深藍 / 天藍"  # zh-Hant names are Traditional, not English
    gallery.deleteLater()
