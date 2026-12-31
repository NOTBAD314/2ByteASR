"""Real find/replace and creator controls. Preserve Enter, unchecked hits and undo."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from tests.test_batch_replace_dialog import app, page, _show, _await, _texts, FindReplaceDialog


def test_blank_replacement_names_the_deletion_before_enter(app, page):
    dialog = FindReplaceDialog(page, page)
    try:
        _show(app, dialog)
        original = _texts(page)
        dialog.find_edit.setText("尼奈")
        assert "删除" in dialog.replace_edit.placeholderText()
        _await(lambda: dialog.preview.count() == 3 and not dialog._search_pending)
        assert "删除" in dialog.all_button.text() and "4" in dialog.all_button.text()
        assert "Enter" in dialog.status_label.text() and "删除" in dialog.status_label.text()
        assert "删除" in dialog.next_button.text()
        assert "删除" in dialog.key_hint.words[1].text()
        dialog.preview.item(1).setCheckState(Qt.Unchecked)
        assert "2" in dialog.all_button.text()
        assert _texts(page) == original
        QTest.keyClick(dialog.find_edit, Qt.Key_Return)
        _await(lambda: page.session.undo_stack.count() == 1)
        assert _texts(page)[0] == '这波打得好'
        assert _texts(page)[1] == original[1]
        assert _texts(page)[3] == '的大招还有十秒'
        page.session.undo_stack.undo()
        assert _texts(page) == original
        dialog.replace_edit.setText("她")
        _await(lambda: not dialog._search_pending and "替换" in dialog.all_button.text())
        assert "删除" not in dialog.replace_edit.placeholderText()
        assert "替换" in dialog.next_button.text()
        assert "替换" in dialog.key_hint.words[1].text()
    finally:
        dialog.close()


def test_invalid_and_valid_creator_choices_before_click(app, page):
    from twobyteasr.studio import creator_review
    dialog = FindReplaceDialog(page, page)
    try:
        _show(app, dialog)
        original = _texts(page)
        db = creator_review.storage()
        db.set_enabled(True)
        creator_review.offer_text(dialog, "尼奈", "尼奈工作室", "c0", False)
        dialog.creator_button.click()
        memory = dialog.creator_review
        _await(lambda: memory.isVisible() and memory.active)
        assert not memory.remember.isEnabled()
        assert "短词" in memory.source.text() and "正文" in memory.source.text()
        assert not memory.pending
        creator_review.offer_text(dialog, "尼奈", "妮奈", "c0", False)
        memory.refresh.click()
        assert memory.remember.isEnabled()
        assert memory.pending.target == '妮奈'
        assert _texts(page) == original
        memory.reject()
    finally:
        dialog.close()
