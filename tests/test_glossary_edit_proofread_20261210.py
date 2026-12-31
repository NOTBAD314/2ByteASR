"""2026-12-10 (user): "make it easier to delete in AI 词库校对, so some words don't pollute the library".

AI 词库校对 (``glossary_proofread``): several terms deleted or 停用 at once with one 撤销修改, their
proposals gone at once; terms worth a second look marked in the list and on their proposals,
with delete / 停用 / one alias right there.
"""
from __future__ import annotations

import os
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QItemSelectionModel, Qt  # noqa: E402

from tests.test_glossary_proofread import APP, _close, _page, _row, _save, _wait  # noqa: E402,F401

CUES = (("c1", 0, 900, "我们一下就到了"), ("c2", 1000, 1900, "古龙来了"), ("c3", 2000, 2900, "这时候别动"),
        ("c4", 3000, 3900, "米亚在哪里"), ("c5", 4000, 4900, "等一下再说"), ("c6", 5000, 5900, "古龙又来了"))


def _library():
    import subtitle_core as legacy
    name = f"校对删词-{uuid.uuid4().hex[:6]}"
    for source, target in (("一下", "伊夏"), ("伊夏", "伊夏"), ("古龙", "骨龙"), ("时", "石"), ("米亚", "蜜雅")):
        legacy.add_learned_mapping(name, source, target, category="角色", origin="AI 联网检索（用户确认）")
    return next(row["id"] for row in legacy.glossary_catalog() if row["name"] == name)


def _open(tmp_path):
    from twobyteasr.projects.studio_project import load_project
    identity = _library()
    path = _save(tmp_path, "删词", CUES, glossary_ids=[identity])
    page = _page()
    page.resize(1500, 920)
    page.open_task(str(path), load_project(path))
    assert _wait(page, 60)
    return page, identity


def _writes(page):
    return {issue["replacement"] for row in page._rows for issue in row["issues"] if not issue["checked"]}


def _item(page, name):
    return next(page.term_list.item(i) for i in range(page.term_list.count()) if page.term_list.item(i).text() == name)


def _select(page, *names):
    model = page.term_list.selectionModel()
    model.clearSelection()
    for name in names:
        index = page.term_list.model().mapFromSource(page.term_list._source.index(page.term_list._items.index(_item(page, name))))
        model.select(index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
    APP.processEvents()


def test_several_terms_deleted_at_once_take_their_proposals_and_one_undo_brings_them_back(tmp_path):
    import subtitle_core as legacy
    page, identity = _open(tmp_path)
    try:
        assert {"伊夏", "骨龙", "蜜雅"} <= _writes(page)
        _select(page, "伊夏", "蜜雅")
        assert page.term_delete.text() == "删除 2" and page.term_toggle.text() == "停用 2"
        page.term_delete.click()
        assert not {"伊夏", "蜜雅"} & _writes(page) and "骨龙" in _writes(page)      # at once, before the rematch
        assert "已从词库删除 2 个词条" in page.status_label.text() and "相关建议去掉了" in page.status_label.text()
        stored = {row["to"] for row in legacy.learned_mappings_for_game(identity)}
        assert stored == {"骨龙", "石"}
        assert len(page._library_edits) == 1 and page.term_undo.isEnabled()
        assert _wait(page, 60)
        assert not {"伊夏", "蜜雅"} & _writes(page)
        page.term_undo.click()                                                         # one undo for both
        assert _wait(page, 60)
        assert {"伊夏", "蜜雅"} <= _writes(page)
        assert {row["to"] for row in legacy.learned_mappings_for_game(identity)} == {"伊夏", "骨龙", "石", "蜜雅"}
    finally:
        _close(page)


def test_disable_keeps_the_term_but_drops_its_proposals_and_shows_it_disabled(tmp_path):
    import subtitle_core as legacy
    page, identity = _open(tmp_path)
    try:
        _select(page, "骨龙")
        page.term_toggle.click()
        assert "骨龙" not in _writes(page) and "已停用 1 个词条" in page.status_label.text()
        assert all(row["correction_enabled"] is False for row in legacy.learned_mappings_for_game(identity)
                   if row["to"] == "骨龙")
        assert _wait(page, 60)
        assert "骨龙" not in _writes(page)
        record = _item(page, "骨龙").record
        assert record.enabled is False                                                  # still listed
        _select(page, "骨龙")
        assert page.term_toggle.text() == "启用"
        page.term_toggle.click()
        assert _wait(page, 60)
        assert "骨龙" in _writes(page) and _item(page, "骨龙").record.enabled
    finally:
        _close(page)


def test_suspicious_terms_are_marked_and_dealt_with_from_their_proposal(tmp_path):
    page, identity = _open(tmp_path)
    menus = []
    page._show_menu = lambda menu, _pos: menus.append({a.text(): a for a in menu.actions()})
    try:
        page._refresh_suspicious()
        marked = {name for (_library, name) in page.term_list.reasons}
        assert {"伊夏", "石"} <= marked and "骨龙" not in marked                     # 一下 is everyday, 石 one character
        assert not page.term_suspicious.isHidden() and page.term_suspicious.text().startswith("可疑")
        shown = page.term_list.show_marked_only(True)
        assert shown == len(page.term_list.reasons)
        assert all(page.term_list.item(i).isHidden() != page.term_list.item(i).marked
                   for i in range(page.term_list.count()))
        page.term_list.show_marked_only(False)
        assert "伊夏" in page.list.suspicious_terms
        # the proposal 一下 → 伊夏 carries 可疑词条; it opens the term's actions
        page.show()
        APP.processEvents()
        page.list.current = "c1"        # its remarks are written out under the sentence looked at
        page.list.ensure_visible("c1")
        page.list.repaint()
        flag = next(((r, i) for r, a, c, i in page.list._hit_boxes if a == "term_flag" and c == "c1"), None)
        assert flag is not None, [(a, c) for _r, a, c, _i in page.list._hit_boxes]
        from PySide6.QtTest import QTest
        QTest.mouseClick(page.list, Qt.MouseButton.LeftButton, pos=flag[0].center().toPoint())
        assert menus
        actions = menus[-1]
        assert any(text.startswith("从词库删除「伊夏」") for text in actions)
        assert any(text.startswith("停用「伊夏」") for text in actions)
        drop = next(action for text, action in actions.items() if text.startswith("只删别名「一下」"))
        drop.trigger()
        assert not any(issue["original"] == "一下" and issue["replacement"] == "伊夏"
                       for row in page._rows for issue in row["issues"] if not issue["checked"])
        assert _wait(page, 60)
        assert "伊夏" in [page.term_list.item(i).text() for i in range(page.term_list.count())]
        # the same actions from the context menu: 停用 is offered there too
        page._term_flag_menu("c2", next(i for i, issue in enumerate(_row(page, "c2")["issues"])
                                        if issue["replacement"] == "骨龙"), None)
        delete = next(action for text, action in menus[-1].items() if text.startswith("从词库删除「骨龙」"))
        delete.trigger()
        assert "骨龙" not in _writes(page)
    finally:
        _close(page)


def test_rejections_in_this_project_mark_a_term(tmp_path):
    page, identity = _open(tmp_path)
    try:
        live, _studio = page._live_project()
        from twobyteasr.glossary.proofread_rules import DECISIONS_KEY
        live.studio_state[DECISIONS_KEY] = {"c2": [{"state": "ignored", "original": "古龙", "replacement": "骨龙"}],
                                            "c6": [{"state": "ignored", "original": "古龙", "replacement": "骨龙"}]}
        page._refresh_suspicious()
        reasons = next(texts for (_library, name), texts in page.term_list.reasons.items() if name == "骨龙")
        assert any("拒绝" in text for text in reasons)
    finally:
        _close(page)
