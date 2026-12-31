"""The term library page around one box (2026-12-21, draft 甲「一个框」).

Left: 新建词库, 找词库, the libraries, 用别人做好的. Right: the library's name, the green box, the words
waiting for a nod, the words. Everything used less sits in 「⋯」. The stores live in a temporary folder.
"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QCheckBox, QComboBox, QLabel, QWidget

import subtitle_core as legacy
from twobyteasr.glossary import glossary_hub as hub
from twobyteasr.glossary.glossary_learning import GlossaryLearningStore
from twobyteasr.glossary.main_ui_glossary import TermLibraryDialog

APP = QApplication.instance() or QApplication([])
WORDS = '今夕 -> 今汐\n声骸（生还、声海）\n守岸人、折枝'


class Owner(QWidget):
    def __init__(self):
        super().__init__()
        self.legacy = legacy
        self.game_box = QComboBox()
        self.game_box.setEditable(True)
        self.terms = QCheckBox()
        self.terms.setChecked(True)
        self.term_hint = QLabel()

    def _enabled_glossary_ids(self):
        return list(legacy.RUNTIME_SETTINGS.setdefault("glossary", {}).get("enabled_glossary_ids", []))

    def _save_glossary_settings(self):
        pass

    def _refresh_content_choices(self):
        pass


@pytest.fixture
def make_page(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(tmp_path / "2ByteASR" / "terms.json"))
    monkeypatch.setattr(legacy, "load_game_profiles", lambda: {})
    monkeypatch.setattr(legacy, "save_runtime_game_history", lambda _name: None, raising=False)
    monkeypatch.setattr(legacy, "RUNTIME_SETTINGS", {"glossary": {}})
    monkeypatch.setattr(hub, "fetch_catalog", lambda **_kwargs: (_ for _ in ()).throw(hub.HubError("offline")))
    pages = []

    def make(*, size=(1500, 860)):
        owner = Owner()
        page = TermLibraryDialog(owner, page_mode=True)
        page.learning_panel.store = GlossaryLearningStore(tmp_path / 'learning.json')
        page._learning_store = page.learning_panel.store
        owner.resize(*size)
        page.resize(*size)
        owner.show()
        page.show()
        APP.processEvents()
        pages.append((page, owner))
        return page

    yield make
    for page, owner in pages:
        if page._task_manager:
            page._task_manager.shutdown(wait_ms=300)
        page.close()
        owner.close()


def library(page, name='鸣潮', rows=()):
    key = legacy.create_learned_content(name, create_new=True)
    for heard, word, category in rows:
        legacy.add_learned_mapping(key, heard, word, category=category, origin='手动')
    page._notify_library_changed()
    page.add_game_item(name, select=True, library_id=key)
    APP.processEvents()
    page.refresh_current_game()
    settle()
    return key


def settle():
    for _ in range(4):
        APP.processEvents()


def seen(page, kind=QAbstractButton):
    return [one for one in page.findChildren(kind) if one.isVisibleTo(page) and one.width() > 1]


def stored(key):
    return {(row['from'], row['to']) for row in legacy.learned_mappings_for_game(key)}


def candidate(page, key, heard, word, context=''):
    page.learning_panel.store.record_manual_edit(context.replace(word, heard) or heard, context or word,
                                                 glossary_id=key, context=context or word)


# ---- the main page
def test_the_page_shows_one_box_and_few_buttons(make_page):
    page = make_page()
    library(page, rows=(('倾斜', '倾泻', '技能'), ('光合', '光合', '技能')))
    words = {button.text() for button in seen(page)}
    assert words == {'新建词库', '兔白记忆', '用别人做好的', '识别时用这本', '分享', '', '记住', '让 AI 上网找', '选一个文件',
                     '全部分类', '只看原文'}
    assert page.word_box.isVisibleTo(page) and not page.word_box.has_text()


def test_the_old_controls_are_gone(make_page):
    page = make_page()
    for name in ('my_tab_button', 'hub_tab_button', 'status_segment', 'term_guide', 'term_editor', 'term_alias_editor',
                 'add_term_button', 'quick_capture_button', 'quick_mapping_button', 'import_terms', 'confirm_all_button',
                 'ai_menu_button', 'library_footer', 'learned_title', 'official_stats', 'selected_type',
                 'selected_avatar', 'display_segment', 'suspicious_chip', 'reference_chip'):
        assert not hasattr(page, name), name


def test_memory_entry_available_without_selecting_a_library(make_page, monkeypatch):
    from twobyteasr.glossary import adaptive_ui
    opened = []
    monkeypatch.setattr(adaptive_ui, "open_memory", opened.append)
    page = make_page()
    assert page.memory_button.isVisibleTo(page)
    page.memory_button.click()
    assert opened == [page]


def test_the_name_and_one_number_stand_above_the_box(make_page):
    page = make_page()
    library(page, rows=(('倾斜', '倾泻', '技能'), ('清线', '倾泻', '技能'), ('光合', '光合', '技能')))
    assert page.selected_title.text() == '鸣潮' and page.selected_stats.text() == '2 个词'
    row = page.game_list.itemWidget(page.game_list.currentItem())
    assert row.count_label.text() == '2' and row.name_label.text() == '鸣潮'


def test_remembering_what_is_in_the_box(make_page):
    page = make_page()
    key = library(page)
    page.word_box.take_text(WORDS)
    assert page.word_box.remember_button.text() == '记住这 4 个'
    page.word_box.remember_button.click()
    settle()
    assert {('今夕', '今汐'), ('生还', '声骸'), ('声海', '声骸'), ('守岸人', '守岸人'), ('折枝', '折枝')} <= stored(key)
    assert not page.word_box.has_text() and page.selected_stats.text() == '4 个词'
    page.undo_term_batch()
    settle()
    assert stored(key) == set() and page.selected_stats.text() == '还没有词'


def test_a_word_goes_into_the_library_named_above_the_box(make_page):
    page = make_page()
    first = library(page, '鸣潮')
    page.word_box.take_text('今夕 -> 今汐')
    second = library(page, '原神')
    assert page.word_box.has_text() and page.selected_title.text() == '原神'
    page.word_box.remember_now()
    assert stored(first) == set() and stored(second) == {('今夕', '今汐'), ('今汐', '今汐')}


def test_words_that_are_there_already_say_so_after_changing_the_library(make_page):
    page = make_page()
    library(page, '鸣潮', rows=(('今夕', '今汐', '角色'),))
    page.word_box.take_text('今夕 -> 今汐')
    assert page.word_box.found.words[0].state == 'known'
    library(page, '原神')
    assert page.word_box.found.words[0].state == 'new'


def test_without_a_library_the_words_make_the_common_one(make_page):
    page = make_page()
    page.word_box.take_text('今夕 -> 今汐')
    page.word_box.remember_now()
    settle()
    assert page.selected_title.text() == '通用词库' and ('今夕', '今汐') in stored(page._library_key())


def test_words_in_the_box_are_kept_from_being_lost(make_page):
    page = make_page()
    key = library(page)
    assert not page.has_pending_edits()
    page.word_box.take_text('今夕 -> 今汐')
    assert page.has_pending_edits()
    from PySide6.QtCore import QTimer
    QTimer.singleShot(0, lambda: next(b for b in page.pending_draft_dialog.buttons() if b.text() == '保存并继续').click())
    assert page.prepare_for_task() is True
    assert ('今夕', '今汐') in stored(key) and not page.word_box.has_text()


def test_a_file_is_read_into_the_box(make_page, tmp_path):
    page = make_page()
    library(page)
    file = tmp_path / 'words.csv'
    file.write_text('规范词,误听写法,分类\n今汐,今夕,角色\n折枝,,角色\n', 'utf-8')
    page.word_box.file_dropped.emit(str(file))
    assert [(w.target, w.heard, w.category) for w in page.word_box.found.words] == [('今汐', ['今夕'], '角色'), ('折枝', [], '角色')]


def test_a_file_of_several_libraries_asks_which_one(make_page, tmp_path):
    import json
    page = make_page()
    library(page)
    file = tmp_path / 'all.json'
    file.write_text(json.dumps({'games': {'a': {'game': '原神', 'mappings': [{'from': '那微莱特', 'to': '那维莱特'}]},
                                          'b': {'game': '异环', 'mappings': [{'from': '早物', 'to': '早雾'}]}}},
                               ensure_ascii=False), 'utf-8')
    page.word_box.file_dropped.emit(str(file))
    menu = page.file_libraries_menu
    assert [button.text() for button in menu.findChildren(QAbstractButton)] == ['原神（1）', '异环（1）']
    menu.findChildren(QAbstractButton)[1].click()
    assert [w.target for w in page.word_box.found.words] == ['早雾']


def test_the_wall_is_filtered_from_one_menu_in_chinese(make_page):
    page = make_page()
    library(page, rows=(('倾斜', '倾泻', 'skill'), ('光合', '光合', '技能'), ('安可', '安可', '角色')))
    page.filter_button.click()
    entries = [button.text() for button in page.filter_menu.findChildren(QAbstractButton)]
    assert '角色' in entries and '技能' in entries and not any(text.isascii() for text in entries)
    next(b for b in page.filter_menu.findChildren(QAbstractButton) if b.text() == '角色').click()
    settle()
    assert page.filter_button.text() == '角色' and page._term_model.rowCount() == 1
    assert not page.filter_menu.isVisible()
    page.filter_button.click()                      # one entry for 「skill」 and 「技能」, and it finds both
    assert [b.text() for b in page.filter_menu.findChildren(QAbstractButton)].count('技能') == 1
    next(b for b in page.filter_menu.findChildren(QAbstractButton) if b.text() == '技能').click()
    settle()
    assert {page._term_model.data_for_row(row)['target'] for row in range(page._term_model.rowCount())} == {'倾泻', '光合'}
    page.filter_button.click()
    next(b for b in page.filter_menu.findChildren(QAbstractButton) if b.text() == '全部分类').click()
    settle()
    assert page.filter_button.text() == '全部分类' and page._term_model.rowCount() == 3


def test_the_shown_language_is_one_menu(make_page):
    page = make_page()
    library(page, rows=(('安可', '安可', '角色'),))
    page.language_button.click()
    entries = [button.text() for button in page.language_menu.findChildren(QAbstractButton)]
    assert entries[0] == '只看原文' and '日本語' in entries and 'English' in entries
    next(b for b in page.language_menu.findChildren(QAbstractButton) if b.text() == 'English').click()
    settle()
    assert page.language_button.text() == 'English' and page.term_display_language.currentData() == 'en'


def test_an_empty_library_says_where_words_come_from(make_page):
    page = make_page()
    library(page)
    assert page.listing_empty.isVisibleTo(page)
    assert {'用别人做好的', '让 AI 上网找', '复制提示词去问网页 AI'} <= {b.text() for b in seen(page.listing_empty)}
    page.search.setText('没有的词')
    page.apply_filter()
    page.word_box.take_text('今夕 -> 今汐')
    page.word_box.remember_now()
    settle()
    assert not page.start_cards.isVisibleTo(page)


def test_when_the_words_in_use_cannot_be_counted_the_switch_says_so(make_page):
    page = make_page()
    library(page)
    page._batch_request_key = key = ('now',)
    page._receive_batch_summary(key, OSError('locked'))
    assert '数不出来' in page.use_game.toolTip()


def test_the_lesson_points_at_what_is_there_and_every_step_can_be_done(make_page):
    """新手教学 → 术语库: each step has its control on the page, and its button does the step."""
    from types import SimpleNamespace
    from PySide6.QtWidgets import QStackedWidget
    from twobyteasr.app.tutorial_chapters import TERMS_LIBRARY, terms_steps
    page = make_page()
    shell = QWidget()
    shell.library, shell._ensure_library = page, lambda: page
    pages = QStackedWidget()
    pages.addWidget(shell)
    window = SimpleNamespace(legacy=legacy, term_library_page=shell, pages=pages, _manage_terms=lambda: None)
    seen_words = []
    for step in terms_steps(window):
        if step.enter:
            step.enter()
        settle()
        assert step.ready is None or step.ready(), step.text
        target = step.target() if step.target else None
        if step.target:
            widget = target[0] if isinstance(target, tuple) else target
            assert widget is not None and widget.isVisibleTo(page), step.text
        if step.done:
            assert not step.done(), step.text
            step.actions[0].run()
            settle()
            assert step.done(), step.text
        seen_words.append(step.text)
    key = window._tutorial_terms_library
    assert page.state['game'] == TERMS_LIBRARY and stored(key) == {('派门', '派蒙'), ('派蒙', '派蒙')}
    assert '派蒙' in page.term_try_result.text() and len(seen_words) == 9


def test_a_short_notice_stays_on_one_line_and_a_long_one_wraps_inside_the_page(make_page):
    page = make_page()
    library(page)
    heights = []
    for text in ('《本地输入验收》做好了', '这一句很长，' * 30):
        page._show_toast(text, 60000)
        toast = [label for label in page.findChildren(QLabel, 'termToast') if not label.isHidden()][-1]
        assert page.rect().contains(toast.geometry())
        heights.append((toast.height() - 18) / toast.fontMetrics().lineSpacing())     # 18: its padding and edge
        toast.hide()
    assert heights[0] < 2 < heights[1]


def test_the_title_over_the_words_is_whole_while_a_word_is_open(make_page, styled):
    page = make_page(size=(1392, 770))
    library(page, rows=(('倾斜', '倾泻', '技能'), ('清线', '倾泻', '技能'), ('光合', '光合', '技能')))
    page._on_card_clicked(page._term_model.index(0, 0))
    settle()
    assert page.names_drawer.isVisible()
    assert not page.wall_title.is_elided() and page.search.width() >= 100


def test_the_open_word_lies_on_a_card_like_the_others(make_page, styled):
    from PySide6.QtGui import QColor
    from twobyteasr.design.home_colours import home_colours
    page = make_page()
    library(page, rows=(('倾斜', '倾泻', '技能'), ('清线', '倾泻', '技能'), ('光合', '光合', '技能')))
    page._on_card_clicked(page._term_model.index(0, 0))
    settle()
    drawer, ground = page.names_drawer, QColor(home_colours().calm.ground)
    picture = page.grab(drawer.geometry().translated(drawer.parentWidget().mapTo(page, drawer.pos()) - drawer.pos())).toImage()
    wide, high = picture.width(), picture.height()

    def apart(x, y):
        return max(abs(a - b) for a, b in zip(picture.pixelColor(x, y).getRgb()[:3], ground.getRgb()[:3]))
    outside = picture.pixelColor(1, 1)
    assert all(picture.pixelColor(x, y) == outside for x, y in ((wide - 2, 1), (1, high - 2), (wide - 2, high - 2)))
    assert apart(wide // 2, 6) <= 3 and apart(wide // 2, high - 8) <= 3


def test_under_a_sheet_the_cards_go_quiet_and_the_ground_round_them_stays(make_page, styled):
    page = make_page()
    library(page)
    before = page.grab().toImage()
    page.rename_current_game()
    settle()
    after = page.grab().toImage()
    card = page.library_sidebar.geometry()
    round_them = [(4, 4), (page.width() - 4, page.height() - 4), (card.right() + 9, card.center().y())]
    assert all(before.pixelColor(*at) == after.pixelColor(*at) for at in round_them)
    assert before.pixelColor(card.left() + 8, card.center().y()) != after.pixelColor(card.left() + 8, card.center().y())


def test_deleting_asks_on_a_card_of_the_page_and_says_how_many_words_go(make_page, styled):
    from PySide6.QtGui import QColor
    from twobyteasr.design.home_colours import home_colours
    page = make_page()
    key = library(page, rows=(('倾斜', '倾泻', '技能'), ('清线', '倾泻', '技能'), ('光合', '光合', '技能')))
    page.delete_current_game()
    settle()
    sheet = page._del_game_sheet
    seen = sheet.grab().toImage().pixelColor(sheet.width() // 2, 6)
    want = QColor(home_colours().calm.ground)
    assert max(abs(a - b) for a, b in zip(seen.getRgb()[:3], want.getRgb()[:3])) <= 3
    words = ' '.join(label.text() for label in sheet.findChildren(QLabel))
    count = len({right for _heard, right in stored(key)})
    assert f'{count} 个词' in words and '不能撤销' in words
    sheet.cancel_button.click()
    settle()
    assert page._del_game_sheet is None and stored(key)
    page.delete_current_game()
    page._del_game_sheet.do_button.click()
    settle()
    assert not stored(key) and page._del_game_sheet is None


def test_the_sheets_of_the_page_are_cards_of_the_page(make_page, styled):
    from PySide6.QtGui import QColor
    from twobyteasr.design.home_colours import home_colours
    from twobyteasr.glossary.glossary_hub_ui import open_submit_sheet
    page = make_page()
    library(page, rows=(('倾斜', '倾泻', '技能'), ('光合', '光合', '技能')))
    want = QColor(home_colours().calm.ground)
    for name, dim, start in (('termAiNoteSheet', 'termAiNoteDim', page.edit_ai_note),
                             ('termHubSubmitSheet', 'termHubSubmitSheetDim', lambda: open_submit_sheet(page, True))):
        start()
        settle()
        sheet = page.findChild(QWidget, name)
        seen = QColor(sheet.grab().toImage().pixelColor(sheet.width() // 2, 5))
        assert max(abs(a - b) for a, b in zip(seen.getRgb()[:3], want.getRgb()[:3])) <= 3, (name, seen.name(), want.name())
        assert page.findChild(QWidget, dim).isVisible()


def test_the_note_for_the_ai_is_kept_and_leaving_the_sheet_changes_nothing(make_page):
    page = make_page()
    key = library(page, rows=(('倾斜', '倾泻', '技能'),))
    page.edit_ai_note()
    sheet = page._ai_note_sheet
    sheet.editor.setPlainText('人名按词库统一。')
    sheet.save_button.click()
    assert legacy.learned_content_note(key) == '人名按词库统一。' and page._ai_note_sheet is None
    page.edit_ai_note()
    sheet = page._ai_note_sheet
    assert sheet.editor.toPlainText() == '人名按词库统一。'
    sheet.editor.setPlainText('别的')
    sheet.dim.pressed.emit()
    assert legacy.learned_content_note(key) == '人名按词库统一。' and page._ai_note_sheet is None


# ---- less used things
def test_everything_else_is_in_the_menu(make_page):
    page = make_page()
    library(page, rows=(('安可', '安可', '角色'),))
    page.more_button.click()
    assert page.more_popup.isVisible()
    order = []
    layout = page.more_popup._layout
    for index in range(layout.count()):
        widget = layout.itemAt(index).widget()
        if widget is not None and hasattr(widget, 'text') and widget.text():
            order.append(widget.text())
    assert order == ['这本词库', '改名字', '存成文件', '写给 AI 的说明', '删掉这本',
                     '外语名', '让 AI 查外语官方名', '确认查到的外语名',
                     '查资料', '官方辞典', '主播和游戏资料',
                     '其他', '试一句', '一次更新几本', 'AI 更新记录', '检查以前自动记下的词']


def test_trying_a_sentence_opens_and_closes(make_page):
    page = make_page()
    library(page, rows=(('倾斜', '倾泻', '技能'),))
    page.term_try_toggle.click()
    assert page.term_try_panel.isVisibleTo(page)
    page.term_try_close.click()
    assert not page.term_try_panel.isVisibleTo(page)


def test_the_ai_finds_words_from_the_box(make_page):
    page = make_page()
    library(page)
    page.word_box.web_button.click()
    assert page.ai_popup.isVisible()
    texts = [button.text() for button in page.ai_popup.findChildren(QAbstractButton)]
    assert {'补上最近版本的新词', '从零整理一整个词库', '从一段文字里挑词'} <= set(texts)
    page.ai_popup.hide()


# ---- words waiting for a nod
def test_waiting_words_are_counted_and_asked_one_by_one(make_page):
    page = make_page()
    key = library(page, '洛克王国', rows=(('光盒', '光合', '技能'),))
    assert not page.nod_strip.isVisibleTo(page)
    candidate(page, key, '那维来特', '那维莱特', '欢迎那维莱特')
    candidate(page, key, '夏落蒂', '夏洛蒂', '又是夏洛蒂')
    page.learning_panel.refresh()
    settle()
    assert page.nod_strip.isVisibleTo(page) and page.nod_badge.value == 2
    page.nod_button.click()
    ask = page.ask_page
    assert page.page_stack.currentWidget() is ask and ask.place.text() == '第 1 个' and ask.total.text() == '一共 2 个'
    first = ask.question
    assert first.heard in ask.title.text() and first.word in ask.title.text() and first.heard in ask.sentence.text()
    ask.yes_button.click()
    settle()
    assert (first.heard, first.word) in stored(key) and ask.place.text() == '第 2 个'
    second = ask.question
    ask.no_button.click()
    settle()
    assert (second.heard, second.word) not in stored(key)
    assert page.page_stack.currentWidget() is page.mine_page and not page.nod_strip.isVisibleTo(page)
    assert page.selected_stats.text() == '2 个词'


def test_later_leaves_the_word_waiting(make_page):
    page = make_page()
    key = library(page)
    candidate(page, key, '那维来特', '那维莱特', '欢迎那维莱特')
    page.learning_panel.refresh()
    page.nod_button.click()
    page.ask_page.later_button.click()
    settle()
    assert stored(key) == set() and page.nod_badge.value == 1 and page.page_stack.currentWidget() is page.mine_page


def test_all_the_rest_at_once(make_page):
    page = make_page()
    key = library(page)
    candidate(page, key, '那维来特', '那维莱特', '欢迎那维莱特')
    candidate(page, key, '夏落蒂', '夏洛蒂', '又是夏洛蒂')
    page.learning_panel.refresh()
    page.nod_button.click()
    page.ask_page.all_button.click()
    settle()
    assert {('那维来特', '那维莱特'), ('夏落蒂', '夏洛蒂')} <= stored(key) and not page.nod_strip.isVisibleTo(page)


def test_words_that_spoil_normal_speech_are_asked_about(make_page):
    page = make_page()
    key = library(page, rows=(('光', '光', '其他'), ('安可', '安可', '角色')))
    assert page.nod_badge.value == 1
    page.nod_button.click()
    ask = page.ask_page
    assert ask.question.kind == 'odd' and ask.yes_button.text() == '留着' and ask.no_button.text() == '删掉它'
    ask.yes_button.click()
    settle()
    assert ('光', '光') in stored(key) and not page.nod_strip.isVisibleTo(page)      # not asked again
    page._notify_library_changed()
    page.refresh_current_game()
    settle()
    assert not page.nod_strip.isVisibleTo(page)


def test_the_strip_steps_aside_while_words_are_in_the_box(make_page):
    page = make_page()
    key = library(page)
    candidate(page, key, '那维来特', '那维莱特', '欢迎那维莱特')
    page.learning_panel.refresh()
    settle()
    page.word_box.take_text('今夕 -> 今汐')
    assert not page.nod_strip.isVisibleTo(page)
    page.word_box.clear()
    assert page.nod_strip.isVisibleTo(page)


# ---- how it stands (seen in the real window, with the application's style sheet)
@pytest.fixture
def styled():
    from twobyteasr.design.theme_manager import apply_theme
    before = APP.styleSheet()
    apply_theme('matcha', APP)
    yield
    APP.setStyleSheet(before)


def test_fields_keep_their_height_and_texts_their_size_under_the_style_sheet(make_page, styled):
    page = make_page()
    library(page, rows=(('光合', '光合', '技能'),))
    assert page.game_search.height() == 42 and page.game_search.sizeHint().height() == 42
    assert page.word_box.text.font().pixelSize() == 17 and page.ask_page.title.font().pixelSize() == 30
    page.show_page('new')
    settle()
    assert page.game_input.height() == 54 and page.game_input.font().pixelSize() == 18


def test_the_words_stand_under_their_title_and_nothing_empty_stands_between(make_page, styled):
    page = make_page()
    key = library(page, rows=(('光合', '光合', '技能'),))
    candidate(page, key, '那维来特', '那维莱特', '欢迎那维莱特')
    page.learning_panel.refresh()
    settle()
    first = page.listing.visualRect(page._term_model.index(0, 0)).topLeft()
    left = page.listing.viewport().mapTo(page.library_content, first).x()
    assert left == page.wall_title.mapTo(page.library_content, page.wall_title.rect().topLeft()).x()
    assert page.nod_strip.y() - page.word_box.geometry().bottom() - 1 == 14
    assert page.listing.visualRect(page._term_model.index(0, 0)).top() + page.listing.viewport().y() == 0
    row = page.game_list.itemWidget(page.game_list.item(0))
    search = page.game_search
    assert row.mapTo(page.library_sidebar, row.rect().topLeft()).x() == search.x() and row.width() == search.width()
    if row.selected:
        row = page.game_list.itemWidget(page.game_list.item(1))
    ground = page.library_sidebar.grab().toImage().pixelColor(8, 200)
    picture = page.library_sidebar.grab().toImage()
    at = row.mapTo(page.library_sidebar, row.rect().bottomLeft())
    assert picture.pixelColor(at.x() + 60, at.y() - 1) == ground     # no plate of its own under a row


def test_the_wall_ends_with_a_whole_row(make_page, styled):
    page = make_page(size=(1240, 760))
    library(page, rows=[(f'词{i}', f'词{i}', '角色') for i in range(80)])
    wall, cell = page.listing, page.listing.gridSize().height()
    assert wall.viewport().height() >= cell and wall.viewport().height() % cell == 0
    wall.verticalScrollBar().setValue(wall.verticalScrollBar().maximum())
    settle()
    assert (wall.verticalScrollBar().value() % cell) == 0
    page.owner.resize(1240, 800)
    page.resize(1240, 800)
    settle()
    assert wall.viewport().height() % cell == 0


def test_the_number_of_waiting_words_stands_out_from_its_strip():
    from twobyteasr.design.home_colours import home_colours
    from twobyteasr.design.ui_theme import THEMES
    from twobyteasr.glossary.glossary_plates import badge_face
    for key in THEMES:
        home = home_colours(THEMES[key], decorated=True)
        face = badge_face(home)
        apart = max(abs(int(face.face[i:i + 2], 16) - int(home.pale[i:i + 2], 16)) for i in (1, 3, 5))
        assert apart >= 40, (key, face.face, home.pale)


def test_a_quiet_area_is_a_ground_its_texts_can_be_read_on():
    from twobyteasr.design.home_colours import home_colours
    from twobyteasr.design.ui_theme import THEMES, contrast_ratio
    from twobyteasr.glossary.glossary_plates import quiet_ground
    for key in THEMES:
        home = home_colours(THEMES[key], decorated=True)
        ground = quiet_ground(home)
        assert contrast_ratio(ground, home.ink) >= 4.5, (key, ground, home.ink)
        assert contrast_ratio(ground, home.calm.soft) >= 3.5, (key, ground, home.calm.soft)


def test_the_quiet_areas_of_the_page_stand_on_that_ground(make_page, styled):
    from PySide6.QtGui import QColor
    from twobyteasr.design.home_colours import home_colours
    from twobyteasr.glossary.glossary_plates import quiet_ground
    page = make_page()
    library(page)
    want = QColor(quiet_ground(home_colours()))
    page._toggle_try_panel()
    page.word_box.web_button.click()
    settle()
    bar = page.ai_popup.findChild(QWidget, 'termAiBar')
    for name, widget in (('ai', bar), ('try', page.term_try_panel)):
        seen = QColor(widget.grab().toImage().pixelColor(widget.width() // 2, 5))
        apart = max(abs(a - b) for a, b in zip(seen.getRgb()[:3], want.getRgb()[:3]))
        assert apart <= 3, (name, seen.name(), want.name())
    page.ai_popup.hide()


def test_a_button_on_an_online_card_stands_out_from_the_card(make_page, styled):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton
    page = make_page()
    card = QFrame(page)
    card.setObjectName('termHubCard')
    button = QPushButton('预览并安装', card)
    button.setObjectName('termHubAction')
    QHBoxLayout(card).addWidget(button)
    card.resize(300, 120)
    card.show()
    settle()
    seen = card.grab().toImage()
    ground = QColor(seen.pixelColor(card.width() // 2, 6))
    face = QColor(seen.pixelColor(button.x() + button.width() // 2, button.y() + 5))
    assert max(abs(a - b) for a, b in zip(ground.getRgb()[:3], face.getRgb()[:3])) >= 8, (ground.name(), face.name())


# ---- a new library
def test_a_new_library_is_one_page(make_page):
    page = make_page()
    page.sidebar_new_button.click()
    new = page.new_library_panel
    assert page.page_stack.currentWidget() is new and new.isVisibleTo(page) and page.game_input.hasFocus() is not None
    assert not page.add_game_button.isEnabled()
    page.game_input.setText('鸣潮')
    new.box.take_text(WORDS)
    assert page.add_game_button.isEnabled() and page.add_game_button.text() == '做好了，记住 4 个词'
    page.add_game_button.click()
    settle()
    key = page._library_key()
    assert page.page_stack.currentWidget() is page.mine_page and page.selected_title.text() == '鸣潮'
    assert ('今夕', '今汐') in stored(key) and page.selected_stats.text() == '4 个词'
    assert key in page.owner._enabled_glossary_ids()
    page.sidebar_new_button.click()
    assert page.game_input.text() == '' and not new.box.has_text()


def test_a_new_library_may_be_empty_and_unused(make_page):
    page = make_page()
    page.sidebar_new_button.click()
    page.game_input.setText('鸣潮')
    page.new_library_panel.use_switch.setChecked(False)
    assert page.add_game_button.text() == '做好了'
    page.add_game_button.click()
    settle()
    assert page.selected_title.text() == '鸣潮' and page._library_key() not in page.owner._enabled_glossary_ids()


def test_giving_up_a_new_library_goes_back(make_page):
    page = make_page()
    library(page)
    before = page.game_list.count()
    page.sidebar_new_button.click()
    page.game_input.setText('没人用过的名字')
    page.new_library_panel.cancel_button.click()
    assert page.page_stack.currentWidget() is page.mine_page and page.game_list.count() == before


def test_a_name_that_exists_adds_to_that_library(make_page):
    page = make_page()
    key = library(page, '鸣潮', rows=(('安可', '安可', '角色'),))
    before = page.game_list.count()
    page.sidebar_new_button.click()
    page.game_input.setText('鸣潮')
    assert page.new_library_panel.name_note.text() == '已经有这本了，词会加进去'
    page.new_library_panel.box.take_text('今夕 -> 今汐')
    page.add_game_button.click()
    settle()
    assert page.game_list.count() == before and {('安可', '安可'), ('今夕', '今汐')} <= stored(key)


def test_a_library_in_the_list_leads_back_from_every_page(make_page):
    page = make_page()
    library(page)
    for name in ('hub', 'new'):
        page.show_page(name)
        row = page.game_list.itemWidget(page.game_list.currentItem())
        QTest.mouseClick(row, Qt.MouseButton.LeftButton)
        assert page.page_stack.currentWidget() is page.mine_page, name


def test_ready_made_libraries_open_from_the_left(make_page):
    page = make_page()
    page.hub_button.click()
    assert page.page_stack.currentWidget() is page.hub_page and page.hub_panel is not None
    page.hub_back_button.click()
    assert page.page_stack.currentWidget() is page.mine_page
    page._set_hub_counts(5, 2)
    assert page.hub_button.text() == '用别人做好的 · 2 本有更新'


def test_the_page_fits_a_small_window(make_page):
    page = make_page(size=(880, 420))
    library(page, rows=[(f'词{i}', f'词{i}', '角色') for i in range(40)])
    settle()
    right = page.library_card.mapTo(page, page.library_card.rect().topRight()).x()
    assert right <= page.width()
    for control in (page.more_button, page.share_button, page.word_box.remember_button, page.filter_button):
        point = control.mapTo(page.library_card, control.rect().topRight())
        assert point.x() <= page.library_card.width(), control.text()


# ---- the parts behind the page
def test_words_kept_on_purpose_are_remembered_per_library(make_page):
    make_page()
    assert hub.kept_words('a', legacy=legacy) == frozenset()
    hub.keep_words('a', ['光', '合'], legacy=legacy)
    hub.keep_words('a', ['光'], legacy=legacy)
    assert hub.kept_words('a', legacy=legacy) == {'光', '合'} and hub.kept_words('b', legacy=legacy) == frozenset()


def test_a_menu_of_a_button_that_does_something_else_opens_only_when_asked(make_page):
    from twobyteasr.glossary.glossary_menu import PlateMenu
    page = make_page()
    menu = PlateMenu(page.word_box.file_button, opens=False)
    menu.add_choices([('原神', 1), ('异环', 2)], None, lambda _value: None)
    page.word_box.file_requested.disconnect()
    page.word_box.file_button.click()
    assert not menu.isVisible()
    menu.show_below()
    assert menu.isVisible()
    menu.hide()


def test_the_name_of_a_library_decides_what_is_new(make_page):
    page = make_page()
    library(page, '鸣潮', rows=(('今夕', '今汐', '角色'),))
    page.show_page('new')
    page.new_library_panel.box.take_text('今夕 -> 今汐\n折枝')
    assert page.add_game_button.text() == '做好了，记住 2 个词'
    page.game_input.setText('鸣潮')
    assert page.add_game_button.text() == '做好了，记住 1 个词'


def test_a_waiting_word_is_changed_and_asked_again(make_page):
    page = make_page()
    key = library(page)
    candidate(page, key, '那维来特', '那维莱特', '欢迎那维莱特')
    page.learning_panel.refresh()
    page.nod_button.click()
    page.ask_page.edit_link.click()
    panel = page.learning_panel
    panel.edit_target.setText('那维莱特大人')
    panel.edit_save.click()
    settle()
    assert page.ask_page.question.word == '那维莱特大人' and page.page_stack.currentWidget() is page.ask_page
    page.ask_page.yes_button.click()
    settle()
    assert ('那维来特', '那维莱特大人') in stored(key)


def test_renaming_a_library_also_says_what_it_is_and_its_language(make_page):
    from twobyteasr.glossary.multilingual_terms import default_language
    page = make_page()
    key = library(page, rows=(('安可', '安可', '角色'),))
    page.rename_game_button.click()
    sheet = page.rename_sheet
    assert sheet.name.text() == '鸣潮' and sheet.kind.currentData() == 'game'
    sheet.name.setText('')
    sheet.save_button.click()
    assert page.rename_sheet is sheet                   # a library needs a name
    sheet.name.setText('鸣潮国际服')
    sheet.kind.setCurrentIndex(sheet.kind.findData('event'))
    sheet.language.setCurrentIndex(sheet.language.findData('ja'))
    sheet.save_button.click()
    settle()
    assert page.selected_title.text() == '鸣潮国际服' and page.rename_sheet is None
    assert legacy.learned_content_type(key) == 'event' and default_language(legacy, key) == 'ja'


def test_reference_words_wait_for_a_nod_too(make_page, monkeypatch):
    page = make_page()
    key = library(page, rows=(('安可', '安可', '角色'),))
    row = {'status': 'reference', 'source': '折枝', 'target': '折枝', 'category': '角色',
           'reference': {'name': '折枝', 'category': '角色'}}
    monkeypatch.setattr(page, '_reference_rows', lambda: [row])
    page.show_page('ask')
    assert page.ask_page.question.kind == 'reference' and page.ask_page.question.word == '折枝'
    page.ask_page.yes_button.click()
    settle()
    assert any(to == '折枝' for _heard, to in stored(key))
