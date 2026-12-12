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


def test_a_pasted_list_opens_the_import_sheet_previewed_and_import_can_be_undone(tmp_path, monkeypatch):
    app, legacy, owner, page = _qt_page(tmp_path, monkeypatch)
    try:
        key = _library(page, app)
        legacy.add_learned_mapping(key, "新海", "新星", origin="手动")
        app.clipboard().setText("星海, 星孩, 新海\n星环：星还、行环\n时 → 石\n伊夏")
        page.term_editor.setFocus()
        QTest.keySequence(page.term_editor, QKeySequence.StandardKey.Paste)
        app.processEvents()
        assert page._import_sheet is not None and page.term_editor.text() == ""
        text = page.import_preview.toPlainText()
        assert text.startswith("可导入 6") and "冲突 1" in text and "可疑 1" in text
        assert page.import_risky.isVisibleTo(page) and not page.import_risky.isChecked()
        page.import_save_button.click()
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


def test_risky_rows_are_imported_only_when_ticked(tmp_path, monkeypatch):
    app, legacy, owner, page = _qt_page(tmp_path, monkeypatch)
    try:
        key = _library(page, app, "测试可疑导入")
        page.open_import_with_text("时 → 石\n一下=伊夏\n骨龙")
        app.processEvents()
        assert "可疑 2" in page.import_preview.toPlainText()
        page.import_risky.setChecked(True)
        page.import_save_button.click()
        app.processEvents()
        assert {("时", "石"), ("一下", "伊夏"), ("骨龙", "骨龙")} <= _stored(legacy, key)
    finally:
        _close(page, owner)


def test_a_file_dropped_on_the_page_opens_the_import_sheet_with_it(tmp_path, monkeypatch):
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
        assert page._import_sheet is not None and "星海" in page.import_editor.toPlainText()
        assert "list.csv" in page.import_sources.info.text()
    finally:
        _close(page, owner)


def test_batch_delete_has_undo_and_the_suspicious_sheet_deletes_or_disables(tmp_path, monkeypatch):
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
        # 可疑词条: 伊夏 (alias 一下), 石 (one character), 然后 (everyday word)
        page._refresh_suspicious_chip()
        assert not page.suspicious_chip.isHidden() and page.suspicious_chip.label.text().startswith("3")
        page.show_suspicious_terms()
        names = [page.suspicious_list.item(i).data(Qt.ItemDataRole.UserRole)[1]
                 for i in range(page.suspicious_list.count())]
        assert sorted(names) == sorted(["伊夏", "石", "然后"])
        for i in range(page.suspicious_list.count()):           # keep 然后 out of this one
            item = page.suspicious_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole)[1] == "然后":
                item.setCheckState(Qt.CheckState.Unchecked)
        page.suspicious_disable.click()
        app.processEvents()
        rows = legacy.learned_mappings_for_game(key)
        assert all(row["correction_enabled"] is False for row in rows if row["to"] in {"伊夏", "石"})
        assert all(row.get("correction_enabled", True) for row in rows if row["to"] == "然后")
        page._refresh_suspicious_chip()
        assert page.suspicious_chip.label.text().startswith("1")              # disabled ones no longer count
        page.term_undo_button.click()
        app.processEvents()
        assert all(row.get("correction_enabled", True) for row in legacy.learned_mappings_for_game(key))
        page.show_suspicious_terms()
        page.suspicious_delete.click()
        app.processEvents()
        assert {to for _f, to in _stored(legacy, key)} == {"骨龙", "蜜雅"}
        page.term_undo_button.click()
        app.processEvents()
        assert {to for _f, to in _stored(legacy, key)} == {"伊夏", "石", "骨龙", "蜜雅", "然后"}
        assert QPoint  # imported for drops
    finally:
        _close(page, owner)
