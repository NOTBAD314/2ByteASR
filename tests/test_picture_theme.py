"""The theme made from the user's own picture (2026-12-20)."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import itertools
from dataclasses import replace

import pytest
from PySide6.QtCore import QSettings, QSize
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
from PySide6.QtWidgets import QApplication

from twobyteasr.design import picture_theme, theme_manager
from twobyteasr.design.control_tokens import control_tokens
from twobyteasr.design.home_colours import home_colours, mix
from twobyteasr.design.ui_theme import THEME_TRAITS, THEMES, contrast_ratio, theme_definition

from tests.test_theme_catalog import READABILITY

PICTURES = {"sunset": ("#1b1440", "#c04a7a", "#ffb37a"), "forest": ("#0b2318", "#3f7a44", "#d9e6bd"), "snow": ("#dfe9f5", "#ffffff", "#9fb4d0"),
            "night": ("#050508", "#101426", "#22304e"), "grey": ("#404040", "#808080", "#c0c0c0"), "red": ("#7a0000", "#ff1010", "#ffd0d0")}


@pytest.fixture
def home(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(picture_theme, "folder", lambda: tmp_path / "appearance")
    monkeypatch.setattr(theme_manager, "_settings", lambda: QSettings(str(tmp_path / "theme.ini"), QSettings.Format.IniFormat))
    known = set(THEMES)
    yield app
    for key in set(THEMES) - known:
        THEMES.pop(key), THEME_TRAITS.pop(key)
    picture_theme._choices.clear()


def painted(path, colours, size=QSize(900, 560)):
    image = QImage(size, QImage.Format.Format_RGB32)
    ramp = QLinearGradient(0, 0, 0, size.height())
    for index, colour in enumerate(colours):
        ramp.setColorAt(index / (len(colours) - 1), QColor(colour))
    painter = QPainter(image)
    painter.fillRect(image.rect(), ramp)
    painter.end()
    assert image.save(str(path))
    return path


@pytest.mark.parametrize("name", sorted(PICTURES))
def test_every_picture_gives_a_readable_theme(home, tmp_path, name):
    choice = picture_theme.take_picture(painted(tmp_path / "a.png", PICTURES[name]))
    assert len(choice.colours) == 5 and choice == picture_theme.take_picture(tmp_path / "a.png")
    for main, brightness, solidity in itertools.product(range(5), (0, 30, 49, 50, 75, 100), (0, 60)):
        wish = picture_theme.measured(replace(choice, main=main, brightness=brightness, solidity=solidity))
        theme = THEMES[picture_theme.register(wish)]
        assert theme.is_light == (brightness >= 50)
        weak = [(a, b, round(contrast_ratio(getattr(theme, a), getattr(theme, b)), 2)) for a, b, need in READABILITY
                if contrast_ratio(getattr(theme, a), getattr(theme, b)) < need - 0.05]
        assert not weak, (main, brightness, weak)
        menu = control_tokens(theme).popup                         # 2026-12-23: light ones had a mid-grey menu
        assert contrast_ratio(theme.text, menu.sheet) >= 4.5 and contrast_ratio(menu.sheet, theme.panel) < (1.35 if theme.is_light else 3)
        assert not theme.is_light or "#ffffff" not in (theme.surface_elevated, menu.sheet)
        for decorated in (True, False):
            colours = home_colours(theme, decorated=decorated)
            for ground, ink in ((colours.calm.ground, colours.ink), (colours.work.ground, colours.ink), (theme.surface, theme.text)):
                alpha = picture_theme.card_alpha(wish, ground, ink)
                for under in (wish.darkest, wish.lightest):       # the picture's own extremes behind the card
                    assert contrast_ratio(ink, mix(under, ground, alpha)) >= 4.5


def test_the_picture_is_kept_and_found_again_after_a_restart(home, tmp_path):
    choice = replace(picture_theme.take_picture(painted(tmp_path / "a.png", PICTURES["sunset"])), solidity=35)
    picture_theme.save(choice)
    key = picture_theme.register(choice)
    assert theme_manager.save_theme_key(key) == key and theme_manager.theme_key() == key
    for table in (THEMES, THEME_TRAITS, picture_theme._choices):
        table.pop(key)
    theme_manager._forget_theme_key()
    assert theme_manager.theme_key() == key and theme_definition(key).key == key
    assert picture_theme.choice_of(key) == choice


@pytest.mark.parametrize("brightness", (20, 90))
def test_a_stored_picture_is_a_theme_when_it_is_chosen_and_at_the_next_start(home, tmp_path, brightness):
    """As the picker does it: stored first, then made known. A light one asked for itself without an end (2026-12-23)."""
    choice = picture_theme.take_picture(painted(tmp_path / "a.png", ("#7a3f86", "#e8c9d4")))
    choice = picture_theme.measured(replace(choice, brightness=brightness))
    picture_theme.save(choice)
    key = picture_theme.register(choice)
    chosen = THEMES[key]
    assert chosen.is_light == (brightness >= 50) and control_tokens(chosen).raised == chosen.surface_elevated
    THEMES.pop(key), THEME_TRAITS.pop(key), picture_theme._choices.clear()          # another process
    assert theme_definition(key) == chosen


def test_a_lost_or_broken_picture_goes_back_to_the_default(home, tmp_path):
    choice = picture_theme.take_picture(painted(tmp_path / "a.png", PICTURES["sunset"]))
    picture_theme.save(choice)
    picture_theme.picture_path(choice).unlink()
    assert picture_theme.load() is None
    assert theme_manager.save_theme_key(choice.key) == "grape"
    (picture_theme.folder() / "picture.json").write_text("{", "utf-8")
    assert picture_theme.load() is None
    (tmp_path / "words.png").write_text("not a picture", "utf-8")
    with pytest.raises(ValueError):
        picture_theme.take_picture(tmp_path / "words.png")


def test_other_colours_blur_and_size(home, tmp_path):
    choice = picture_theme.take_picture(painted(tmp_path / "a.png", PICTURES["sunset"], QSize(5200, 3000)))
    kept = QImage(str(picture_theme.picture_path(choice)))
    assert max(kept.width(), kept.height()) == picture_theme.LONG_EDGE
    groups = [picture_theme.recoloured(choice, group) for group in range(3)]
    assert groups[0] == choice and len({group.colours[group.main] for group in groups}) == 3
    for clarity in (0, 50, 100):
        shown = picture_theme.backdrop(replace(choice, clarity=clarity), QSize(1640, 912))
        assert shown.size() == QSize(1640, 912)
    assert picture_theme.glass("grape", "#112233", "#ffffff") == "#112233"


def test_only_the_picture_in_use_is_kept(home, tmp_path):
    first = picture_theme.take_picture(painted(tmp_path / "a.png", PICTURES["sunset"]))
    second = picture_theme.take_picture(painted(tmp_path / "b.png", PICTURES["forest"]))
    picture_theme.drop_other_pictures(second)
    assert not picture_theme.picture_path(first).exists() and picture_theme.picture_path(second).is_file()
