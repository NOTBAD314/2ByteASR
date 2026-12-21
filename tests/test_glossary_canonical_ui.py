"""Actual Qt form actions with isolated glossary storage."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QMimeData, QTimer, Qt
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QCheckBox, QLabel, QWidget
import subtitle_core as legacy
from twobyteasr.glossary.main_ui_glossary import TermLibraryDialog

APP = QApplication.instance() or QApplication([])


class Owner(QWidget):
    def __init__(self):
        super().__init__()
        self.legacy = legacy
        self.game_box = QComboBox()
        self.game_box.setEditable(True)
        self.terms = QCheckBox()
        self.term_hint = QLabel()
        self.refreshes = 0

    def _enabled_glossary_ids(self):
        return list(legacy.RUNTIME_SETTINGS.get('glossary', {}).get('enabled_glossary_ids', []))

    def _save_glossary_settings(self):
        pass

    def _refresh_content_choices(self):
        self.refreshes += 1


@pytest.fixture
def dialog(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy, 'LEARNED_TERMS_PATH', str(tmp_path / 'terms.json'))
    monkeypatch.setattr(legacy, 'load_game_profiles', lambda: {})
    monkeypatch.setattr(legacy, 'RUNTIME_SETTINGS', {'glossary': {'enabled_glossary_ids': []}})
    owner = Owner()
    page = TermLibraryDialog(owner, page_mode=True)
    page.resize(1200, 850)
    yield page
    page._task_manager and page._task_manager.shutdown(wait_ms=300)
    page.close()
    owner.close()


def create(page, name):
    page.game_input.setText(name)
    page.create_game()
    APP.processEvents()
    page.refresh_current_game()


def test_create_add_and_multi_enable_announce_real_result(dialog):
    create(dialog, '瓦罗兰特')
    assert dialog.owner.refreshes
    dialog.word_box.take_text('BerLIN（Borlin）')
    assert [(word.target, word.heard) for word in dialog.word_box.found.words] == [('BerLIN', ['Borlin'])]
    dialog.word_box.remember_now()
    assert {(r['from'], r['to']) for r in legacy.learned_mappings_for_game('瓦罗兰特')} == {
        ('BerLIN', 'BerLIN'), ('Borlin', 'BerLIN')}
    dialog.use_selected_game()
    import time

    def wait_for_summary(text):
        deadline = time.monotonic() + 4
        while text not in dialog.use_game.toolTip() and time.monotonic() < deadline:
            APP.processEvents()
            time.sleep(.02)
        assert text in dialog.use_game.toolTip()

    wait_for_summary('有效词 1 个')
    create(dialog, '另一个库')
    dialog.use_selected_game()
    assert len(dialog.owner._enabled_glossary_ids()) == 2
    wait_for_summary('1 个空词库')
    assert '还没有词' in dialog.batch_warning.text() and not dialog.batch_warning.isHidden()


def test_quick_arrow_parse_and_filtered_bulk_scope(dialog):
    create(dialog, '测试')
    dialog.word_box.take_text('Borlin → BerLIN')
    assert [(word.target, word.heard) for word in dialog.word_box.found.words] == [('BerLIN', ['Borlin'])]
    dialog.word_box.remember_now()
    dialog.word_box.take_text('S0PP')
    dialog.word_box.remember_now()
    dialog.search.setText('berlin')
    dialog.apply_filter()
    dialog.listing.selectAll()
    assert len(dialog._selected_rows_by_status()['confirmed']) == 1
    # 2026-12-10: a one-language term is deleted at once; 撤销 on the toast brings it back.
    dialog.remove_selected_terms()
    assert APP.activeModalWidget() is None
    assert [r['to'] for r in legacy.learned_mappings_for_game('测试')] == ['S0PP']
    dialog.term_undo_button.click()
    assert {r['to'] for r in legacy.learned_mappings_for_game('测试')} == {'BerLIN', 'S0PP'}


def test_case_only_form_edit_uses_atomic_edit(dialog):
    create(dialog, '测试')
    legacy.add_learned_mapping('测试', 'berlin', 'berlin')
    mapping = legacy.learned_mappings_for_game('测试')[0]
    dialog._show_edit_sheet(mapping)
    dialog.edit_canonical.setText('BerLIN')
    dialog.edit_save_button.click()
    assert legacy.learned_mappings_for_game('测试')[0]['to'] == 'BerLIN'


def test_import_preview_preserves_confirmed_spelling_export_and_rename(dialog, tmp_path):
    create(dialog, '测试')
    legacy.add_learned_mapping('测试', 'BerLIN', 'BerLIN')
    legacy.add_learned_mapping('测试', 'Borlin', 'BerLIN')
    library_id = legacy.resolve_glossary_identity('测试')
    dialog.show_import_dialog()
    dialog.import_editor.setPlainText('berlin\nBorlin → 别人\ns0pp → S0PP')
    assert '冲突' in dialog.import_preview.toPlainText()
    assert 'BerLIN' in dialog.import_preview.toPlainText()
    dialog.import_save_button.click()
    assert {row['to'] for row in legacy.learned_mappings_for_game(library_id)} == {'BerLIN', 'S0PP'}
    dialog.use_selected_game()
    dialog._rename_library(library_id, '新显示名')
    assert library_id in dialog.owner._enabled_glossary_ids()
    assert dialog.state['game'] == '新显示名'
    target = tmp_path / 'export.json'
    dialog._export_library_to(target)
    from twobyteasr.glossary.multilingual_terms import parse_import
    rows = parse_import(target.read_text('utf8'))
    assert {name['name'] for row in rows for name in row['names'].values()} == {'BerLIN', 'S0PP'}


def test_try_sentence_uses_real_shared_resolver(dialog):
    create(dialog, '测试')
    legacy.add_learned_mapping('测试', 'Borlin', 'BerLIN')
    dialog.owner.resize(1250, 900)
    dialog.owner.show()
    dialog.show()
    APP.processEvents()
    dialog.term_try_input.setText('Borlin也没有接住')
    dialog.try_sentence()
    APP.processEvents()
    assert 'BerLIN也没有接住' in dialog.term_try_result.text()
    assert '替换 1 处' in dialog.term_try_result.text()
    label = dialog.term_try_result
    input_top = dialog.term_try_input.mapTo(dialog.term_try_panel, dialog.term_try_input.rect().topLeft()).y()
    label_top = label.mapTo(dialog.term_try_panel, label.rect().topLeft()).y()
    assert label_top >= input_top + dialog.term_try_input.height()
    ancestor = label.parentWidget()
    while ancestor is not None and ancestor is not dialog:
        top = label.mapTo(ancestor, label.rect().topLeft()).y()
        assert top >= 0 and top + label.height() <= ancestor.height(), (ancestor.objectName(), label.geometry(), ancestor.geometry())
        ancestor = ancestor.parentWidget()
    # 2026-11-03 card wall: the trial is its own row under the add panel; the
    # next shown row (the cards) must still start under the grown trial.
    panel = dialog.term_try_panel
    body = panel.parentWidget().layout()
    position = body.indexOf(panel)
    below = next(body.itemAt(index).widget() for index in range(position + 1, body.count())
                 if body.itemAt(index).widget() is not None and body.itemAt(index).widget().isVisible())
    assert panel.geometry().bottom() <= panel.parentWidget().height()
    assert below.geometry().top() >= panel.geometry().bottom()


def test_duplicate_labels_have_two_actual_ids_without_phantom_row(dialog):
    first = legacy.create_learned_content('同名库', create_new=True)
    second = legacy.create_learned_content('同名库', create_new=True)
    legacy.add_learned_mapping(first, 'BerLIN', 'BerLIN')
    legacy.add_learned_mapping(second, 'S0PP', 'S0PP')
    assert dialog.add_game_item('同名库') is None
    dialog.add_game_item('同名库', library_id=first)
    selected = dialog.add_game_item('同名库', library_id=second, select=True)
    dialog.refresh_current_game()
    assert dialog.state['library_id'] == second
    assert {r['to'] for r in dialog.state['mappings']} == {'S0PP'}
    ids = [dialog.game_list.item(i).data(Qt.ItemDataRole.UserRole + 1) for i in range(dialog.game_list.count())]
    assert ids.count(first) == 1 and ids.count(second) == 1
    assert '同名库' not in ids


def test_keyboard_alone_remembers_words_and_a_name_of_two_words_stays_whole(dialog):
    create(dialog, '本地输入测试')
    dialog.owner.show(); dialog.show(); APP.processEvents()
    dialog.owner.activateWindow(); APP.processEvents()
    # 2026-12-21: one box. Return starts the next word, Ctrl+Return remembers them, Tab leaves the box.
    text = dialog.word_box.text
    text.setFocus()
    QTest.keyClicks(text, 'NoxMist -> NoX7')
    QTest.keyClick(text, Qt.Key.Key_Return)
    QTest.keyClicks(text, 'Silent Hill')
    assert not legacy.learned_mappings_for_game('本地输入测试')
    QTest.keyClick(text, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert not dialog.word_box.has_text()
    QTest.keyClick(text, Qt.Key.Key_Tab)
    assert not text.hasFocus()
    rows = legacy.learned_mappings_for_game('本地输入测试')
    assert {('NoxMist', 'NoX7'), ('Silent Hill', 'Silent Hill')} <= {(r['from'], r['to']) for r in rows}


def test_normal_ime_preedit_does_not_save_or_consume_space(dialog):
    create(dialog, '输入法测试')
    event = QInputMethodEvent('夜 星', [])
    text = dialog.word_box.text
    APP.sendEvent(text, event)
    assert not legacy.learned_mappings_for_game('输入法测试')
    assert text.toPlainText() == ''
    commit = QInputMethodEvent()
    commit.setCommitString('夜星')
    APP.sendEvent(text, commit)
    assert not legacy.learned_mappings_for_game('输入法测试')
    assert text.toPlainText() == '夜星'
    dialog.word_box.remember_button.click()
    assert legacy.learned_mappings_for_game('输入法测试')[0]['to'] == '夜星'


def test_batch_mapping_table_edits_conflicts_and_real_revision_restore(dialog):
    from twobyteasr.glossary.terminology import snapshot_glossaries
    create(dialog, '通用解析测试')
    library_id = legacy.resolve_glossary_identity('通用解析测试')
    before = snapshot_glossaries(legacy, (library_id,))
    dialog.show_import_dialog(mapping_mode=True)
    dialog.import_editor.setPlainText('NoxMist -> NoX7\nSkyDust\tSkY9\ncommon Alpha\ncommon Beta\nSpider-Man')
    assert [r['status'] for r in dialog._import_rows] == ['ready', 'ready', 'conflict', 'conflict', 'invalid']
    assert dialog.has_pending_edits()
    # Resolving both sides explicitly in the table is the user confirmation.
    dialog.import_table.item(4, 1).setText('spider')
    dialog.import_table.item(4, 2).setText('Spider-Man')
    assert dialog._import_rows[4]['status'] == 'ready'
    dialog.import_save_button.click()
    rows = legacy.learned_mappings_for_game(library_id)
    assert {(r['from'], r['to']) for r in rows} == {
        ('NoxMist', 'NoX7'), ('SkyDust', 'SkY9'), ('spider', 'Spider-Man')}
    after = snapshot_glossaries(legacy, (library_id,))
    assert before.digest != after.digest
    assert before.libraries[0].revision < after.libraries[0].revision
    assert not dialog.has_pending_edits()
    dialog.use_selected_game()
    assert library_id in dialog.owner._enabled_glossary_ids()
    # Reload through the real file loader and effective snapshot/resolver.
    restored = snapshot_glossaries(legacy, (library_id,))
    assert restored.digest == after.digest
    dialog.term_try_input.setText('NoxMist SkyDust spider')
    dialog.try_sentence()
    assert 'NoX7 SkY9 Spider-Man' in dialog.term_try_result.text()


def test_single_conflict_preserves_unsubmitted_draft(dialog):
    create(dialog, '冲突测试')
    legacy.add_learned_mapping('冲突测试', 'common', 'Alpha')
    dialog.word_box.take_text('common -> Beta')
    word = dialog.word_box.found.words[0]
    assert (word.state, word.on, 'Alpha' in word.note) == ('clash', False, True)
    dialog.word_box.remember_now()
    assert dialog.word_box.text.toPlainText() == 'common -> Beta'
    assert [(r['from'], r['to']) for r in legacy.learned_mappings_for_game('冲突测试')] == [('common', 'Alpha')]
    dialog.word_box.clear()


def test_mapping_editor_accepts_tab_and_table_paste_without_global_tab_override(dialog):
    create(dialog, '表格输入')
    dialog.show_import_dialog(mapping_mode=True)
    editor = dialog.import_editor
    editor.setPlainText('NorthAsh')
    editor.moveCursor(editor.textCursor().MoveOperation.End)
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    QTest.keyClicks(editor, 'NorTH4')
    assert editor.toPlainText() == 'NorthAsh\tNorTH4'
    assert dialog._import_rows[0]['status'] == 'ready'
    mime = QMimeData()
    mime.setText('\nSouthAsh\tSouTH3\nEastAsh\tEasT2')
    editor.insertFromMimeData(mime)
    assert [(r['from'], r['to']) for r in dialog._import_rows] == [
        ('NorthAsh', 'NorTH4'), ('SouthAsh', 'SouTH3'), ('EastAsh', 'EasT2')]
    dialog.import_save_button.click()


def test_mapping_draft_cancel_guard_preserves_input_until_explicit_discard(dialog):
    create(dialog, '批量草稿')
    dialog.show_import_dialog(mapping_mode=True)
    dialog.import_editor.setPlainText('NorthAsh NorTH4')
    def choose(text):
        message = dialog.pending_draft_dialog
        next(button for button in message.buttons() if button.text() == text).click()
    QTimer.singleShot(0, lambda: choose('返回编辑'))
    assert dialog.prepare_for_task() is False
    assert dialog.has_pending_edits()
    assert not legacy.learned_mappings_for_game('批量草稿')
    QTimer.singleShot(0, lambda: choose('放弃输入并继续'))
    assert dialog.prepare_for_task() is True
    assert not dialog.has_pending_edits()
    assert not legacy.learned_mappings_for_game('批量草稿')
