"""The software's own faces can be chosen (2026-12-18, user: 「软件本身的字体可以更改，比如识别记录那些的
猫啃什锦黑或思源黑体等，可以让用户自行更改字体」). 设置 → 外观 → 界面字体 / 点缀字体; the stacks in
design/typography.py take the choice when they load, so it shows at the next start."""
import importlib
import json

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.design import interface_fonts


@pytest.fixture(scope='module', autouse=True)
def application():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def typography_with(monkeypatch):
    """Load the stacks as a start-up with these saved choices would; the defaults come back after."""
    from twobyteasr.design import typography

    def load(body='', accent=''):
        monkeypatch.setattr(interface_fonts, 'stored_choice', lambda preferences=None: (body, accent))
        interface_fonts.chosen_families.cache_clear()
        return importlib.reload(typography)
    yield load
    monkeypatch.undo()
    interface_fonts.chosen_families.cache_clear()
    importlib.reload(typography)


def test_saved_keys_turn_into_the_names_that_lead_each_stack():
    assert interface_fonts.families_for('') == ()
    assert interface_fonts.families_for('Source Han Sans SC') == ()                  # the body default
    assert interface_fonts.families_for('MaokenAssortedSans', accent=True) == ()     # the accent default
    assert interface_fonts.families_for('MaokenAssortedSans') == ('MaokenAssortedSans',)
    assert interface_fonts.families_for('Source Han Sans SC', accent=True)[0] == 'Source Han Sans SC Heavy'
    assert 'Source Han Serif SC' in interface_fonts.families_for('Source Han Serif SC')
    assert interface_fonts.families_for('KaiTi') == ('KaiTi',)                       # installed on this computer


def test_stored_choice_reads_the_studio_preferences(tmp_path, monkeypatch):
    path = tmp_path / 'settings.json'
    path.write_text(json.dumps({'studio_preferences': {'ui_font_family': ' KaiTi ', 'accent_font_family': 7}}),
                    encoding='utf-8')
    monkeypatch.setattr(interface_fonts, '_settings_path', lambda: path)
    assert interface_fonts.stored_choice() == ('KaiTi', '')
    path.write_text('{broken', encoding='utf-8')
    assert interface_fonts.stored_choice() == ('', '')


def test_nothing_chosen_keeps_the_faces_as_they_were(typography_with):
    typography = typography_with()
    assert typography.UI_FONT_FAMILIES == typography.DEFAULT_FONT_FAMILIES
    assert typography.UI_FONT_FAMILIES[0] == 'Source Han Sans SC Medium'
    assert typography.TITLE_FONT_FAMILIES[0] == 'Source Han Sans SC Heavy'
    assert typography.PLAYFUL_FONT_FAMILIES[0] == 'MaokenAssortedSans'
    assert typography.CONTENT_FONT_FAMILIES == typography.UI_FONT_FAMILIES


def test_a_chosen_body_face_leads_body_emphasis_and_input_boxes(typography_with):
    typography = typography_with(body='Source Han Serif SC')
    assert typography.UI_FONT_FAMILIES[0] == 'Source Han Serif SC Medium'
    assert typography.CONTENT_FONT_FAMILIES[0] == 'Source Han Serif SC Medium'
    assert typography.TITLE_FONT_FAMILIES[0] == 'Source Han Serif SC Medium'          # emphasis: the same face, heavy
    assert typography.UI_FONT_STACK.startswith('"Source Han Serif SC Medium"')
    assert typography.PLAYFUL_FONT_FAMILIES[0] == 'MaokenAssortedSans'               # the accent is its own choice
    sheet = typography.emphasis_qss('QLabel#x { font-weight: 800; }')
    assert 'font-family: "Source Han Serif SC Medium"' in sheet
    from PySide6.QtGui import QFont
    font = QFont(); font.setFamilies(list(typography.UI_FONT_FAMILIES))
    typography.weighted_font(font, 400)
    assert font.families()[0] == 'Source Han Serif SC Medium'
    typography.weighted_font(font, 800)
    assert font.families()[0] == 'Source Han Serif SC Medium'


def test_maoken_everywhere_but_typed_text_still_reads_its_case(typography_with):
    typography = typography_with(body='MaokenAssortedSans', accent='Source Han Sans SC')
    assert typography.UI_FONT_FAMILIES[0] == 'MaokenAssortedSans'
    assert 'MaokenAssortedSans' not in typography.CONTENT_FONT_FAMILIES             # small capitals for lower case
    assert typography.PLAYFUL_FONT_FAMILIES[0] == 'Source Han Sans SC Heavy'         # 识别记录 … in 思源黑体
    assert typography.PLAYFUL_FONT_STACK.startswith('"Source Han Sans SC Heavy"')


def test_preferences_save_the_two_faces_and_leave_them_when_untouched(tmp_path, monkeypatch):
    from twobyteasr.app import application_settings as settings
    path = tmp_path / 'settings.json'
    monkeypatch.setattr(settings, 'studio_settings_path', lambda: path)
    settings.save_hub_preferences('', True, 60, 9, True, True, ui_font_family='KaiTi',
                                  accent_font_family='Source Han Sans SC')
    settings.save_hub_preferences('', True, 120, 9, True, True)
    saved = json.loads(path.read_text('utf-8'))['studio_preferences']
    assert (saved['ui_font_family'], saved['accent_font_family']) == ('KaiTi', 'Source Han Sans SC')
    assert interface_fonts.stored_choice(saved) == ('KaiTi', 'Source Han Sans SC')
    settings.save_hub_preferences('', True, 120, 9, True, True, ui_font_family='', accent_font_family='')
    saved = json.loads(path.read_text('utf-8'))['studio_preferences']
    assert interface_fonts.stored_choice(saved) == ('', '')


def test_the_appearance_page_offers_both_choices(tmp_path):
    from twobyteasr.app.application_settings_ui import ApplicationSettingsDialog
    dialog = ApplicationSettingsDialog(None, {'ui_font_family': 'MaokenAssortedSans', 'accent_font_family': 'Gone Font'},
                                       tmp_path, browse=lambda *a: None, clear_recent=lambda: None,
                                       reset_layout=lambda: None)
    dialog.ensure_section('外观')
    body, accent = dialog.ui_font_choice, dialog.accent_font_choice
    assert body.itemData(0) == '' and '思源黑体' in body.itemText(0)
    assert accent.itemData(0) == '' and '猫啃什锦黑' in accent.itemText(0)
    assert body.choice() == 'MaokenAssortedSans'
    assert accent.choice() == 'Gone Font' and '这台电脑上没有' in accent.currentText()
    keys = [body.itemData(i) for i in range(body.count())]
    assert 'Source Han Serif SC' in keys and 'MaokenAssortedSans' in keys
    accent_keys = [accent.itemData(i) for i in range(accent.count())]
    assert 'Source Han Sans SC' in accent_keys                                        # 思源黑体 for the accent
    from PySide6.QtCore import Qt
    assert body.itemData(keys.index('Source Han Serif SC'), Qt.ItemDataRole.FontRole).families()[0] \
        == 'Source Han Serif SC Medium'                                               # each name in its own face
    preview = dialog.findChild(type(dialog.theme_preview_hint), 'settingsFontPreview')
    assert 'MaokenAssortedSans' in preview.text()
    body.setCurrentIndex(0)
    assert 'Source Han Sans SC Medium' in preview.text()
    dialog.deleteLater()
