"""What the acceptance scripts do on 术语库 since 2026-12-21: one box takes the words, one menu filters the cards."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest


def write_word(page, written: str, heard: str = '') -> None:
    """The word stands in the box, not saved yet."""
    page.word_box.take_text(f'{written}（{heard}）' if heard else written)
    page.word_box.settle()                      # read now instead of a moment after the last key


def remember(page, written: str, heard: str = '') -> None:
    """Write the word and press 「记住」."""
    write_word(page, written, heard)
    button = page.word_box.remember_button
    if not button.isVisible() or not button.isEnabled():
        raise AssertionError(f'「记住」 cannot be pressed for {written!r}: {button.text()}')
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def use_library(page, on: bool = True) -> None:
    """「识别时用这本」. A library somebody just made is in use already."""
    if page.use_game.isChecked() != on:
        QTest.mouseClick(page.use_game, Qt.MouseButton.LeftButton)


def show_status(page, status: str = '') -> None:
    """The 「只看」 part of the 「全部分类」 menu: confirmed / reference / hidden / conflict, '' shows all."""
    page._set_filters(status=status)


def conflicts(page) -> int:
    """How many cards the menu counts as 「写法有冲突的」."""
    return int((getattr(page, '_card_stats', None) or {}).get('conflict') or 0)


def open_ai_menu(page) -> None:
    """「让 AI 上网找」 opens the things an AI can do for this library."""
    QTest.mouseClick(page.word_box.web_button, Qt.MouseButton.LeftButton)
