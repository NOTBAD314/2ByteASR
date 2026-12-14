"""A sign that is no word stays what it is in every language, whatever the catalogues give as somebody's translation.

``次`` (times, behind a number) is ``×`` in English. The language pass looks up what a widget shows in the translations to
find its source, so every close button of the app read 次 in Chinese and 回 in Japanese.
"""
import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QListWidget, QPushButton, QTabBar, QTableWidget, QTableWidgetItem, QWidget

from twobyteasr import i18n
from twobyteasr.i18n import bind_text, tr, translate
from twobyteasr.i18n_widgets import _reverse_translations, add_combo_item, apply

SIGNS = ('×', '✕', '…', '›', '‹', '+', '−', '2', '4', '2×', '1.5×', '×2', '№', '・', ', ', '; ', '、', '；', '●', '100%')
LANGUAGES = ('zh', 'en', 'ja', 'zh-Hant', 'ko', 'ru')


@pytest.fixture
def root():
    app = QApplication.instance() or QApplication([])
    widget = QWidget()
    yield widget
    widget.deleteLater()
    app.processEvents()


def test_a_sign_on_any_widget_stays_in_every_language_and_back(root):
    buttons = [QPushButton(sign, root) for sign in SIGNS]
    labels = [QLabel(sign, root) for sign in SIGNS]
    combo, tabs, table, listing = QComboBox(root), QTabBar(root), QTableWidget(1, len(SIGNS), root), QListWidget(root)
    combo.addItems(SIGNS)
    listing.setProperty('i18nItems', True)
    listing.addItems(SIGNS)
    for index, sign in enumerate(SIGNS):
        tabs.addTab(sign)
        table.setHorizontalHeaderItem(index, QTableWidgetItem(sign))
        buttons[index].setToolTip(sign)
    for language in (*LANGUAGES, 'zh', 'ja', 'zh'):
        apply(root, language)
        for found in ([button.text() for button in buttons], [button.toolTip() for button in buttons], [label.text() for label in labels],
                      [combo.itemText(index) for index in range(combo.count())], [tabs.tabText(index) for index in range(tabs.count())],
                      [table.horizontalHeaderItem(index).text() for index in range(len(SIGNS))],
                      [listing.item(index).text() for index in range(listing.count())]):
            assert tuple(found) == SIGNS, language


def test_a_word_whose_translation_is_a_sign_still_comes_back(root):
    bound, plain, combo = bind_text(QLabel(root), '次'), QLabel('次', root), QComboBox(root)
    add_combo_item(combo, '2 位', 2)
    for language, times, digits in (('en', '×', '2'), ('ja', '回', '2桁'), ('zh', '次', '2 位'), ('en', '×', '2'), ('zh', '次', '2 位')):
        apply(root, language)
        assert (bound.text(), plain.text()) == (times, times)
        assert combo.itemText(0) == translate('2 位', language)
        if language != 'ja':
            assert combo.itemText(0) == digits


def test_no_sign_is_taken_for_a_translation():
    for language in i18n.TRANSLATED_LANGUAGES:
        i18n.language_table(language)
    assert [text for text in _reverse_translations() if not any(map(str.isalpha, text))] == []
    assert tr('、') == translate('、')               # asked for by name it is still a word of the catalogue


def test_the_progress_window_has_its_title_in_english_and_japanese():
    assert translate('请稍候', 'en') == 'Please wait' and translate('请稍候', 'ja') == 'しばらくお待ちください'
    assert translate('请稍候', 'zh-Hant') == '請稍候'


def test_the_close_button_of_a_dialog_is_a_cross_in_every_language(root):
    from twobyteasr.app.rounded_dialog import RoundedDialogShell
    from PySide6.QtWidgets import QDialog
    dialog = QDialog(root)
    shell = RoundedDialogShell(dialog, QWidget(), title='标题')
    for language in ('en', 'zh', 'ja', 'zh'):
        apply(dialog, language)
        assert shell.close_button.text() == '×'
