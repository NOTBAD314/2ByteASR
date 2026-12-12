"""2026-12-10 (user): add terms more easily, and delete polluting ones easily in AI 词库校对.

The shared, Qt-free part (``twobyteasr/glossary/term_batch.py``): pasted lists, batch delete /
disable / add with one undo, suspicious terms.
"""
from __future__ import annotations

import json
import uuid

import pytest

import subtitle_core as legacy
from twobyteasr.glossary.main_ui_glossary import preview_term_import
from twobyteasr.glossary.term_batch import (
    TermRef, add_terms, delete_terms, is_everyday, many_hits_threshold, record_edit, rejection_counts,
    set_terms_enabled, suspicious_terms, term_word_reasons)
from twobyteasr.glossary.term_editing import library_terms
from twobyteasr.glossary.terminology import TermResolver, snapshot_glossaries


def _library(name, *pairs):
    name = f"{name}-{uuid.uuid4().hex[:6]}"          # the isolated store outlives one run
    for source, target in pairs:
        legacy.add_learned_mapping(name, source, target, category="角色", origin="手动")
    return next(row["id"] for row in legacy.glossary_catalog() if row["name"] == name)


def _pairs(rows):
    return [(row["from"], row["to"], row.get("category", "其他")) for row in rows]


def _stored(identity):
    return {(row["from"], row["to"]) for row in legacy.learned_mappings_for_game(identity)}


# ----------------------------------------------------------------- pasted lists
# Through the import sheet's own preview (``preview_term_import``), the path users run.

def test_every_common_way_of_writing_a_term_list_is_read():
    text = "\n".join((
        "1. 伊夏",                      # numbered
        "米亚=蜜雅",                     # heard = correct
        "星海, 星孩, 新海",              # canonical, aliases
        "星环：星还、行环",              # canonical：aliases
        "奥术（傲术、奥数）",            # canonical（aliases）
        "阿尔法、贝塔、伽马",            # three terms
        '"克拉肯" -> "海妖王"',          # quoted, as before
        "银翼,角色,银一",               # a category cell
        "A-17 号",                       # a hyphen inside a name is not a separator
        "",
    ))
    assert _pairs(preview_term_import(text)) == [
        ("伊夏", "伊夏", "其他"), ("米亚", "蜜雅", "其他"),
        ("星海", "星海", "其他"), ("星孩", "星海", "其他"), ("新海", "星海", "其他"),
        ("星环", "星环", "其他"), ("星还", "星环", "其他"), ("行环", "星环", "其他"),
        ("奥术", "奥术", "其他"), ("傲术", "奥术", "其他"), ("奥数", "奥术", "其他"),
        ("阿尔法", "阿尔法", "其他"), ("贝塔", "贝塔", "其他"), ("伽马", "伽马", "其他"),
        ("克拉肯", "海妖王", "其他"),
        ("银翼", "银翼", "角色"), ("银一", "银翼", "角色"),
        ("A-17 号", "A-17 号", "其他"),
    ]
    assert [row["line"] for row in preview_term_import("甲乙\n\n丙丁")] == [1, 3]
    assert preview_term_import("=蜜雅")[0]["status"] == "invalid"


def test_bulleted_lines_are_read_like_plain_ones():
    """12-10 review: a 「- 」 bullet sent the paste to the web-AI reader, which kept each line as one term."""
    def rows(text):
        return [(row["from"], row["to"], row["category"], row["status"]) for row in preview_term_import(text)]
    assert rows("- 古龙 → 骨龙\n- 米亚=蜜雅") == [("古龙", "骨龙", "其他", "ready"), ("米亚", "蜜雅", "其他", "ready")]
    assert rows("- 星海, 星孩") == [("星海", "星海", "其他", "ready"), ("星孩", "星海", "其他", "ready")]
    assert rows("## 角色\n- 阿尔法、贝塔、伽马") == [
        ("阿尔法", "阿尔法", "角色", "ready"), ("贝塔", "贝塔", "角色", "ready"), ("伽马", "伽马", "角色", "ready")]
    # After a colon the web AI writes a note, as before: only the name is kept.
    assert rows("- 艾琳：女主角") == [("艾琳", "艾琳", "其他", "ready")]


def test_preview_dedupes_flags_conflicts_and_risky_rows_without_writing(tmp_path):
    identity = _library("粘贴预览", ("星孩", "星海"), ("新海", "新星"))
    before = json.dumps(legacy.load_learned_term_payload(), sort_keys=True, ensure_ascii=False)
    rows = preview_term_import("星海, 星孩, 新海\n伊夏\n伊夏\n时 → 石\n一下=伊夏",
                               legacy.learned_mappings_for_game(identity))
    status = {(row["from"], row["to"]): row["status"] for row in rows}
    assert status[("星孩", "星海")] == "duplicate"           # already in the library
    assert status[("新海", "星海")] == "conflict"            # 新海 already writes 新星
    assert [row["status"] for row in rows if row["from"] == "伊夏"] == ["ready", "duplicate"]   # pasted twice
    risky = {(row["from"], row["to"]): row.get("risk", "") for row in rows}
    assert "只有一个字" in risky[("时", "石")]
    assert "常用词" in risky[("一下", "伊夏")]
    assert not risky[("伊夏", "伊夏")]
    assert json.dumps(legacy.load_learned_term_payload(), sort_keys=True, ensure_ascii=False) == before


def test_the_import_sheet_reads_pasted_lists_and_files_the_same_way(tmp_path):
    from twobyteasr.glossary.term_import_files import load_import_file
    rows = preview_term_import("星环：星还、行环\n奥术（傲术）\n时 → 石")
    assert [(r["from"], r["to"]) for r in rows if r["status"] == "ready"] == [
        ("星环", "星环"), ("星还", "星环"), ("行环", "星环"), ("奥术", "奥术"), ("傲术", "奥术"), ("时", "石")]
    assert rows[-1].get("risk")                                          # flagged, still 'ready'
    path = tmp_path / "terms.txt"
    path.write_text("星环，星还，行环\n阿尔法、贝塔\n", encoding="utf-8")
    loaded = load_import_file(path)
    assert [(r["from"], r["to"]) for r in preview_term_import(loaded["text"])] == [
        ("星环", "星环"), ("星还", "星环"), ("行环", "星环"), ("阿尔法", "阿尔法"), ("贝塔", "贝塔")]
    # a mapping-mode line keeps its old two-column reading
    assert [(r["from"], r["to"]) for r in preview_term_import("元神 原神", mapping_mode=True)] == [("元神", "原神")]


# ----------------------------------------------------------------- batch writes and undo

def test_add_terms_writes_once_skips_risky_rows_and_undoes(tmp_path):
    identity = _library("批量添加", ("银翼", "银翼"))
    rows = preview_term_import("星海, 星孩\n时 → 石", legacy.learned_mappings_for_game(identity))
    edit = add_terms(legacy, identity, rows)
    assert edit.count == 2 and _stored(identity) == {("银翼", "银翼"), ("星海", "星海"), ("星孩", "星海")}
    edit.undo(legacy)
    assert _stored(identity) == {("银翼", "银翼")}
    edit = add_terms(legacy, identity, rows, include_risky=True)
    assert ("时", "石") in _stored(identity)


def test_delete_terms_removes_many_terms_across_libraries_in_one_undoable_write(tmp_path):
    first = _library("删除甲", ("一下", "伊夏"), ("伊夏", "伊夏"), ("时", "石"), ("古龙", "骨龙"))
    second = _library("删除乙", ("然后", "然后"), ("米亚", "蜜雅"))
    revision = legacy.load_learned_term_payload()["games"][first].get("revision")
    edit = delete_terms(legacy, [(first, "伊夏"), TermRef(first, "石"), {"library_id": second, "canonical": "然后"},
                                 (first, "不存在")])
    assert edit.count == 3 and set(edit.names) == {"伊夏", "石", "然后"} and edit.skipped == ("不存在",)
    assert set(edit.library_ids) == {first, second}
    assert _stored(first) == {("古龙", "骨龙")} and _stored(second) == {("米亚", "蜜雅")}
    assert legacy.load_learned_term_payload()["games"][first]["revision"] == int(revision or 0) + 1
    edit.undo(legacy)
    assert _stored(first) == {("一下", "伊夏"), ("伊夏", "伊夏"), ("时", "石"), ("古龙", "骨龙")}
    assert _stored(second) == {("然后", "然后"), ("米亚", "蜜雅")}


def test_undo_refuses_after_a_later_edit_elsewhere(tmp_path):
    identity = _library("撤销保护", ("一下", "伊夏"), ("古龙", "骨龙"))
    edit = delete_terms(legacy, [(identity, "伊夏")])
    legacy.add_learned_mapping(identity, "米亚", "蜜雅", origin="手动")
    with pytest.raises(ValueError):
        edit.undo(legacy)
    assert ("米亚", "蜜雅") in _stored(identity) and ("一下", "伊夏") not in _stored(identity)


def test_disable_keeps_the_term_listed_but_out_of_correction_and_undoes(tmp_path):
    identity = _library("停用", ("一下", "伊夏"), ("伊夏", "伊夏"), ("古龙", "骨龙"))
    edit = set_terms_enabled(legacy, [(identity, "伊夏")], False)
    assert edit.count == 1
    rows = [row for row in legacy.learned_mappings_for_game(identity) if row["to"] == "伊夏"]
    assert len(rows) == 2 and all(row["correction_enabled"] is False for row in rows)   # existing field, rows kept
    snapshot = snapshot_glossaries(legacy, [identity])
    record = next(r for r in library_terms(snapshot) if r.canonical == "伊夏")
    assert record.enabled is False and next(r for r in library_terms(snapshot) if r.canonical == "骨龙").enabled
    assert TermResolver(snapshot)                                  # the resolver skips correction_enabled=False rows
    assert set_terms_enabled(legacy, [(identity, "伊夏")], False).count == 0           # already disabled
    edit.undo(legacy)
    assert all(row.get("correction_enabled", True) for row in legacy.learned_mappings_for_game(identity))
    again = set_terms_enabled(legacy, [(identity, "伊夏")], False)
    set_terms_enabled(legacy, [(identity, "伊夏")], True)
    assert all(row.get("correction_enabled", True) for row in legacy.learned_mappings_for_game(identity))
    assert again.count == 1


def test_record_edit_gives_existing_writers_the_same_undo(tmp_path):
    identity = _library("旧写入", ("一下", "伊夏"), ("古龙", "骨龙"))
    removed, edit = record_edit(legacy, [identity], lambda: legacy.delete_learned_mappings(identity, [("一下", "伊夏")]),
                                action="delete", names=["伊夏"])
    assert removed and edit and edit.names == ("伊夏",) and _stored(identity) == {("古龙", "骨龙")}
    edit.undo(legacy)
    assert _stored(identity) == {("一下", "伊夏"), ("古龙", "骨龙")}


def test_delete_and_disable_work_on_multilingual_concepts(tmp_path):
    from twobyteasr.glossary.multilingual_terms import concepts_from_entry, mutate
    identity = _library("概念", ("一下", "伊夏"), ("古龙", "骨龙"))
    mutate(legacy, identity, lambda rows, entry: None)          # migrate the library to concepts
    assert legacy.load_learned_term_payload()["games"][identity].get("concepts")
    set_terms_enabled(legacy, [(identity, "伊夏")], False)
    record = next(r for r in library_terms(snapshot_glossaries(legacy, [identity])) if r.canonical == "伊夏")
    assert record.enabled is False
    edit = delete_terms(legacy, [(identity, "伊夏")])
    names = [r.canonical for r in library_terms(snapshot_glossaries(legacy, [identity]))]
    assert "伊夏" not in names and "骨龙" in names
    edit.undo(legacy)
    assert "伊夏" in [r.canonical for r in library_terms(snapshot_glossaries(legacy, [identity]))]
    assert concepts_from_entry  # imported for the migration above


# ----------------------------------------------------------------- suspicious terms

def test_suspicious_terms_name_short_everyday_frequent_and_rejected_entries():
    from twobyteasr.glossary.term_editing import LibraryTerm
    records = [LibraryTerm("lib", "库", name, aliases, "其他", False, "d") for name, aliases in (
        ("伊夏", ("一下",)), ("石", ("时",)), ("然后", ()), ("骨龙", ("古龙",)), ("蜜雅", ("米亚",)),
        ("星海", ("星孩",)), ("奥术", ()))]
    found = suspicious_terms(records, hits={"骨龙": 2, "蜜雅": 1, "星海": 2, "奥术": 19},
                             rejections={"蜜雅": 3, "星海": 1}, captions=40)
    texts = {key[1]: " ".join(template for template, _params in reasons) for key, reasons in found.items()}
    assert set(texts) == {"伊夏", "石", "然后", "奥术", "蜜雅"}
    assert "常用词" in texts["伊夏"] and "一个字" in texts["石"] and "本身是常用词" in texts["然后"]
    assert "建议" in texts["奥术"] and "拒绝" in texts["蜜雅"]
    assert many_hits_threshold({"a": 2, "b": 2, "c": 40}, 10) == 6
    assert term_word_reasons("古龙") == [] and not is_everyday("古龙") and is_everyday("然后")
    decisions = {"c1": [{"state": "ignored", "replacement": "蜜雅"}, {"state": "ignored", "replacement": "蜜雅"}],
                 "c2": [{"state": "ignored", "replacement": "星海"}, {"state": "other", "replacement": "蜜雅"}]}
    assert rejection_counts(decisions) == {"蜜雅": 2, "星海": 1}
