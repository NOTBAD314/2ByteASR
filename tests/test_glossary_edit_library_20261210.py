"""2026-12-10 (user): add terms to the term library more easily; delete in batches, undoable.

术语库 page (``main_ui_glossary.TermLibraryDialog``): a list pasted into the one-line box or
dropped on the page opens the import sheet previewed (more ways of writing a list, conflicts and
risky rows counted, risky rows left out unless ticked); import, batch delete and the 可疑词条
sheet each end with 撤销.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QItemSelectionModel, QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent, QKeySequence  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from tests.test_glossary_ai_web_import import _qt_page  # noqa: E402


def _library(page, app, name="测试删词"):
    page.game_input.setText(name)
    page.create_game()
    app.processEvents()
    page.refresh_current_game()
    return page._library_key()


def _stored(legacy, key):
    return {(row["from"], row["to"]) for row in legacy.learned_mappings_for_game(key)}


def _close(page, owner):
    page._task_manager and page._task_manager.shutdown(wait_ms=300)
    page.close()
    owner.close()


def test_a_pasted_list_is_shown_as_words_and_remembering_them_can_be_undone(tmp_path, monkeypatch):
    app, legacy, owner, page = _qt_page(tmp_path, monkeypatch)
    try:
        key = _library(page, app)
        legacy.add_learned_mapping(key, "新海", "新星", origin="手动")
        app.clipboard().setText("星海（星孩、新海）\n星环：星还、行环\n时 → 石\n伊夏")
        page.word_box.text.setFocus()
        QTest.keySequence(page.word_box.text, QKeySequence.StandardKey.Paste)
        page.word_box.settle()
        app.processEvents()
        words = {word.target: word for word in page.word_box.found.words}
        assert set(words) == {"星海", "星环", "石", "伊夏"}
        assert words["星海"].heard == ["星孩"] and "新星" in words["星海"].note      # 新海 belongs to 新星 already
        assert (words["石"].state, words["石"].on) == ("risky", False)
        page.word_box.remember_button.click()
        app.processEvents()
        stored = _stored(legacy, key)
        assert {("星海", "星海"), ("星孩", "星海"), ("星环", "星环"), ("伊夏", "伊夏")} <= stored
        assert ("时", "石") not in stored and ("新海", "新星") in stored and ("新海", "星海") not in stored
        assert page.term_undo_toast is not None and page.term_undo_toast.isVisibleTo(page)
        page.term_undo_button.click()
        app.processEvents()
        assert _stored(legacy, key) == {("新海", "新星")}
    finally:
        _close(page, owner)


def test_risky_words_are_remembered_only_when_ticked(tmp_path, monkeypatch):
    app, legacy, owner, page = _qt_page(tmp_path, monkeypatch)
    try:
        key = _library(page, app, "测试可疑导入")
        page.open_import_with_text("时 → 石\n一下=伊夏\n骨龙")
        app.processEvents()
        words = page.word_box.found.words
        assert [(word.target, word.state, word.on) for word in words] == \
            [("石", "risky", False), ("伊夏", "risky", False), ("骨龙", "new", True)]
        for index, word in enumerate(words):
            if word.state == "risky":
                QTest.mouseClick(page.word_box.chips, Qt.MouseButton.LeftButton,
                                 pos=page.word_box.chips.chip_rect(index).center().toPoint())
        page.word_box.remember_button.click()
        app.processEvents()
        assert {("时", "石"), ("一下", "伊夏"), ("骨龙", "骨龙")} <= _stored(legacy, key)
    finally:
        _close(page, owner)


def test_a_file_dropped_anywhere_on_the_page_is_read_into_the_box(tmp_path, monkeypatch):
    app, legacy, owner, page = _qt_page(tmp_path, monkeypatch)
    try:
        _library(page, app, "测试拖入")
        path = tmp_path / "list.csv"
        path.write_text("术语,别名\n星海,星孩\n", encoding="utf-8")
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        event = QDropEvent(QPointF(20, 20), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier)
        page.dropEvent(event)
        app.processEvents()
        assert [(word.target, word.heard) for word in page.word_box.found.words] == [("星海", ["星孩"])]
    finally:
        _close(page, owner)


def test_batch_delete_has_undo_and_odd_words_are_asked_about(tmp_path, monkeypatch):
    app, legacy, owner, page = _qt_page(tmp_path, monkeypatch)
    try:
        key = _library(page, app, "测试批删")
        for source, target in (("一下", "伊夏"), ("时", "石"), ("古龙", "骨龙"), ("米亚", "蜜雅"), ("然后", "然后")):
            legacy.add_learned_mapping(key, source, target, origin="手动")
        page._notify_library_changed()
        page.refresh_current_game()
        app.processEvents()
        model, listing = page._term_model, page.listing
        selection = listing.selectionModel()
        for row in range(model.rowCount()):
            if model.data_for_row(row).get("target") in {"骨龙", "蜜雅"}:
                selection.select(model.index(row, 0), QItemSelectionModel.SelectionFlag.Select
                                 | QItemSelectionModel.SelectionFlag.Rows)
        page.remove_selected_terms()
        app.processEvents()
        assert not {"骨龙", "蜜雅"} & {to for _f, to in _stored(legacy, key)}
        page.term_undo_button.click()
        app.processEvents()
        assert {("古龙", "骨龙"), ("米亚", "蜜雅")} <= _stored(legacy, key)
        # 2026-12-21: 伊夏 (heard as 一下), 石 (one character), 然后 (everyday word) wait for a nod
        assert page._odd_waiting == 3 and page.nod_strip.isVisibleTo(page)
        page.nod_button.click()
        app.processEvents()
        assert sorted(one.word for one in page.ask_page.questions) == sorted(["伊夏", "石", "然后"])
        while page.ask_page.question is not None:
            want = page.ask_page.question.word == "然后"
            (page.ask_page.yes_button if want else page.ask_page.no_button).click()
            app.processEvents()
        assert {to for _f, to in _stored(legacy, key)} == {"骨龙", "蜜雅", "然后"}
        assert not page._odd_waiting                                      # 然后 is kept: never asked again
        page.term_undo_button.click()
        app.processEvents()
        assert {to for _f, to in _stored(legacy, key)} == {"伊夏", "石", "骨龙", "蜜雅", "然后"}
        assert QPoint  # imported for drops
    finally:
        _close(page, owner)
