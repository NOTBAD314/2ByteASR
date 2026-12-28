"""譯文打到一半，畫面重新整理（例如另一條字幕剛翻譯完）時，打到一半的內容不能不見。"""
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtWidgets import QApplication

from tests.test_manual_translation_track import app, page  # noqa: F401  (fixture)
from twobyteasr.studio.studio_translation_edit import TranslationTextEdit
from twobyteasr.subtitle_rules import subtitle_translation as st


def test_typed_text_stays_and_is_saved_afterwards(page):
    editor = TranslationTextEdit(page)
    editor.bind(page.project, "171", "")
    editor.insertPlainText("打到一半")
    editor.bind(page.project, "171", "")
    assert editor.toPlainText() == "打到一半"
    editor.commit()
    assert st.records_of(page.project)["171"]["text"] == "打到一半"
    editor.deleteLater()


def test_text_still_in_the_input_method_stays(page):
    editor = TranslationTextEdit(page)
    editor.bind(page.project, "171", "原本")
    QApplication.sendEvent(editor, QInputMethodEvent("ni hao", []))
    editor.bind(page.project, "171", "重新整理帶來的內容")
    commit = QInputMethodEvent()
    commit.setCommitString("你好")
    QApplication.sendEvent(editor, commit)
    assert "你好" in editor.toPlainText() and "原本" in editor.toPlainText()
    editor.deleteLater()


def test_an_untouched_editor_does_follow_the_refresh(page):
    editor = TranslationTextEdit(page)
    editor.bind(page.project, "171", "舊譯文")
    editor.bind(page.project, "171", "新譯文")
    assert editor.toPlainText() == "新譯文"
    editor.deleteLater()
