"""The one box words go into on the term library page (2026-12-21, draft 甲)."""
from __future__ import annotations

import time

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.glossary.glossary_word_box import WordBox
from twobyteasr.glossary.glossary_words import Word


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def box(app):
    rows = []
    widget = WordBox(existing=lambda: rows)
    widget.rows = rows
    widget.resize(1180, 186)
    widget.show()
    app.processEvents()
    yield widget
    widget.close()
    widget.deleteLater()


def write(box, text):
    box.text.setPlainText(text)
    box.settle()


def click(box, index):
    QTest.mouseClick(box.chips, Qt.MouseButton.LeftButton, pos=box.chips.chip_rect(index).center().toPoint())


def test_empty_it_has_one_field_three_buttons_and_nothing_to_press_yet(box):
    assert box.remember_button.text() == "记住" and not box.remember_button.isEnabled()
    assert box.web_button.isEnabled() and box.file_button.isEnabled()
    assert not box.found_area.isVisible()
    assert "拖进来" in box.text.placeholderText()


def test_typing_shows_the_words_and_the_button_says_how_many(box):
    write(box, "今夕 -> 今汐\n长离")
    assert box.found_area.isVisible() and "2" in box.found_title.text()
    assert box.remember_button.text() == "记住这 2 个" and box.remember_button.isEnabled()


def test_a_click_takes_a_word_out_and_puts_it_back(box):
    write(box, "今汐、长离")
    click(box, 0)
    assert box.remember_button.text() == "记住这 1 个"
    assert [word.target for word in box.found.chosen] == ["长离"]
    click(box, 0)
    assert box.remember_button.text() == "记住这 2 个"


def test_words_taken_out_stay_out_while_more_is_typed(box):
    write(box, "今汐、长离")
    click(box, 0)
    write(box, "今汐、长离、吟霖")
    assert [word.target for word in box.found.chosen] == ["长离", "吟霖"]


def test_a_word_that_is_there_already_cannot_be_turned_on(box):
    box.rows.append({"from": "今汐", "to": "今汐"})
    write(box, "今汐")
    click(box, 0)
    assert not box.remember_button.isEnabled() and box.found.chosen == []


def test_the_library_changing_is_noticed(box):
    write(box, "今汐")
    assert box.remember_button.isEnabled()
    box.rows.append({"from": "今汐", "to": "今汐"})
    box.refresh()
    assert not box.remember_button.isEnabled()


def test_remember_hands_over_what_is_on(box):
    got = []
    box.remember_requested.connect(got.append)
    write(box, "今汐、长离")
    click(box, 1)
    box.remember_button.click()
    assert [[word.target for word in words] for words in got] == [["今汐"]]


def test_control_enter_remembers_and_enter_is_a_new_line(box):
    got = []
    box.remember_requested.connect(got.append)
    write(box, "今汐")
    box.text.moveCursor(box.text.textCursor().MoveOperation.End)
    QTest.keyClick(box.text, Qt.Key.Key_Return)
    assert not got and box.text.toPlainText() == "今汐\n"
    QTest.keyClick(box.text, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert len(got) == 1


def test_remember_pressed_right_after_typing_takes_everything_typed(box):
    got = []
    box.remember_requested.connect(got.append)
    write(box, "今汐")
    box.text.setPlainText("今汐\n长离")
    box.remember_now()
    assert [word.target for word in got[0]] == ["今汐", "长离"]


def test_the_keyboard_reaches_every_word(box):
    write(box, "今汐、长离")
    box.chips.setFocus()
    QTest.keyClick(box.chips, Qt.Key.Key_Right)
    QTest.keyClick(box.chips, Qt.Key.Key_Space)
    assert [word.target for word in box.found.chosen] == ["今汐"]


def test_lines_it_did_not_read_are_said_and_lead_to_the_details(box):
    asked = []
    box.details_requested.connect(lambda: asked.append(True))
    write(box, "今夕 ->\n今汐")
    assert box.unread_link.isVisible() and "1" in box.unread_link.text()
    box.unread_link.click()
    assert asked == [True]


def test_sentences_offer_the_ai_and_its_words_replace_them(app, box):
    seen = []
    def pick(text, cancelled):
        seen.append(text)
        return [Word("今汐", ["今夕"], "角色"), Word("长离")]
    box.pick_with_ai = pick
    guide = "打本的时候注意看血条，别站太近，等她转身再输出就可以了，这样最稳。"
    write(box, guide)
    assert box.pick_link.isVisible() and not box.remember_button.isEnabled()
    box.pick_link.click()
    end = time.monotonic() + 5
    while box.picking and time.monotonic() < end:
        app.processEvents(); time.sleep(0.01)
    assert seen == [guide]
    assert [(word.target, word.heard, word.category) for word in box.found.words] == \
        [("今汐", ["今夕"], "角色"), ("长离", [], "其他")]
    box.text.undo()
    assert box.text.toPlainText() == guide


def test_an_ai_failure_says_why_and_keeps_the_text(app, box):
    def pick(text, cancelled):
        raise ValueError("还没有填 Key")
    box.pick_with_ai = pick
    guide = "打本的时候注意看血条，别站太近，等她转身再输出就可以了，这样最稳。"
    write(box, guide)
    box.pick_link.click()
    end = time.monotonic() + 5
    while box.picking and time.monotonic() < end:
        app.processEvents(); time.sleep(0.01)
    assert "还没有填 Key" in box.found_title.text() and box.text.toPlainText() == guide


def test_without_an_ai_the_link_is_not_there(box):
    write(box, "打本的时候注意看血条，别站太近，等她转身再输出就可以了，这样最稳。")
    assert not box.pick_link.isVisible()


def test_a_file_dropped_on_the_text_goes_to_the_page_not_into_the_text(box, tmp_path):
    path = tmp_path / "词.txt"
    path.write_text("今汐", "utf-8")
    got = []
    box.file_dropped.connect(got.append)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    event = QDropEvent(QPointF(20, 20), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    box.text.dropEvent(event)
    assert [str(item).replace("\\", "/") for item in got] == [str(path).replace("\\", "/")]
    assert box.text.toPlainText() == ""


def test_one_word_does_not_move_the_page_and_many_words_make_it_grow(box):
    small = box.wanted_height()
    write(box, "今汐")
    assert box.wanted_height() == small
    write(box, "、".join(f"长一点的词语{number}（听错{number}）" for number in range(12)))
    grown = box.wanted_height()
    assert grown > small
    write(box, "、".join(f"长一点的词语{number}（听错{number}）" for number in range(400)))
    assert box.wanted_height() <= grown + 3 * 46 + 3 * 30      # three rows of chips and four lines at most
    box.clear()
    assert box.wanted_height() == small and not box.found_area.isVisible() and box.found.words == []


def test_two_thousand_words_are_one_widget_and_quick(app, box):
    text = "\n".join(f"词语{number}（错{number}、误{number}）" for number in range(2000))
    start = time.perf_counter()
    write(box, text)
    box.grab()
    assert time.perf_counter() - start < 3
    assert box.remember_button.text() == "记住这 2000 个"
    assert len(box.found_area.findChildren(type(box.chips))) == 1


def test_a_draft_is_text_that_is_not_remembered_yet(box):
    assert not box.has_text()
    write(box, "今汐")
    assert box.has_text()


def test_the_page_may_send_picking_elsewhere_first(box):
    asked = []
    box.pick_with_ai = lambda text, cancelled: []
    box.may_pick = lambda: asked.append(1)          # says what is missing itself, and gives nothing back
    box.take_text('先别急着开大，等她把队友都拉过来以后再打。这样的话伤害会高很多，记得留一个技能。')
    box.pick()
    assert asked and not box.picking


def test_the_button_is_loud_only_when_there_is_something_to_remember():
    box = WordBox()
    assert box.remember_button.role == 'quiet' and not box.remember_button.isEnabled()
    box.take_text('今夕 -> 今汐')
    assert box.remember_button.role == 'main' and box.remember_button.isEnabled()
    box.clear()
    assert box.remember_button.role == 'quiet'
