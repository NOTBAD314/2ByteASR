"""智能校對清單：原文和它的譯文排在同一組、按時間排；忽略過的建議不再出現（同一個字換個來源也一樣），但文字改了、換了譯文層就要重新問；存下來的校對紀錄重開後一字不差。"""
import copy
import json
from types import SimpleNamespace

import pytest

from twobyteasr.glossary.proofread_groups import group_rows, regroup_rows, subtitle_count
from twobyteasr.glossary.proofread_retention import put_records, restore_row, review_state, row_record
from twobyteasr.glossary.proofread_rules import DECISIONS_KEY, decision_for, full_word_pair, is_ignored, normalize_occurrence
from twobyteasr.glossary.terminology import TermResolver, snapshot_from_pairs
from twobyteasr.studio.studio_text_tools import TextOccurrence
from twobyteasr.studio.subtitle_text_targets import TextTarget


def target(cue, layer="original", storage="cue", track=""):
    return TextTarget(cue, layer, "ja" if layer == "translation" else "zh", track, storage)


def line(key, start, **where):
    return dict(cue_id=key, start_ms=start, end_ms=start + 900, time=f"t{start}", speaker=f"人{start}", speaker_id=f"S{start}", target=target(**where), base=f"文字{key}", issues=[])


def listed(rows, cues, sources=None, **options):
    entries = [SimpleNamespace(key=row["cue_id"], target=row["target"], source_cue_id=(sources or {}).get(row["cue_id"], "")) for row in rows]
    return group_rows(rows, entries, SimpleNamespace(cues=[SimpleNamespace(id=key, start_ms=start, end_ms=end) for key, start, end in cues]), **options)


# --- 分組 -------------------------------------------------------------------

def test_a_line_and_its_translation_stand_together_in_time_order():
    rows = [line("b:tr", 5000, cue="b", layer="translation"), line("a:tr", 1000, cue="a", layer="translation"), line("b", 5000, cue="b"), line("a", 1000, cue="a"), line("c", 1000, cue="c")]
    ordered, places = listed(rows, [("a", 1000, 1900), ("b", 5000, 5900), ("c", 1000, 1500)], bilingual=True)
    assert [row["cue_id"] for row in ordered] == ["c", "a", "a:tr", "b", "b:tr"]                              # 同時開始時先結束的在前
    assert [row["number"] for row in ordered] == ["#1", "#2", "#2", "#3", "#3"] and places == {"c": [0], "a": [1, 2], "b": [3, 4]}
    assert [(row["group_first"], row["group_last"], row["group_secondary"]) for row in ordered] == [(True, True, False), (True, False, False), (False, True, True), (True, False, False), (False, True, True)]
    assert ordered[2]["group_fields"] == ("a", "a:tr") and subtitle_count(ordered) == 3
    assert [row["translation_missing"] for row in ordered] == [True, False, False, False, False]
    assert not any(row["translation_missing"] for row in listed(rows, [("a", 1000, 1900), ("b", 5000, 5900), ("c", 1000, 1500)])[0])


def test_an_imported_translation_joins_the_line_it_belongs_to():
    rows = [line("jp7", 1100, cue="jp7", layer="translation", track="T2"), line("a", 1000, cue="a"), line("alone", 300, cue="alone", layer="translation", track="T2")]
    ordered, places = listed(rows, [("a", 1000, 1900)], {"jp7": "a"})
    assert [row["cue_id"] for row in ordered] == ["alone", "a", "jp7"] and places["a"] == [1, 2]
    assert ordered[2]["time"] == "t1000" and ordered[2]["speaker"] == "人1000" and ordered[2]["speaker_id"] == "S1000"            # 顯示原句的時間和說話人
    assert ordered[2]["audio_cue_id"] == "a" and ordered[0]["group_id"] == "alone"


def test_another_sort_order_keeps_the_pairs():
    rows = [line("a", 1000, cue="a"), line("a:tr", 1000, cue="a", layer="translation"), line("b", 5000, cue="b"), line("b:tr", 5000, cue="b", layer="translation")]
    ordered, _places = listed(rows, [("a", 1000, 1900), ("b", 5000, 5900)])
    ordered, places = regroup_rows([ordered[3], ordered[1], ordered[2], ordered[0]])
    assert [row["cue_id"] for row in ordered] == ["b", "b:tr", "a", "a:tr"] and places == {"b": [0, 1], "a": [2, 3]}
    assert [row["number"] for row in ordered] == ["#1", "#1", "#2", "#2"] and [row["group_first"] for row in ordered] == [True, False, True, False]
    assert [row["group_last"] for row in ordered] == [False, True, False, True] and [row["group_secondary"] for row in ordered] == [False, True, False, True]


# --- 忽略 -------------------------------------------------------------------

def proposal(kind="term", span=(0, 2), original="古龙", replacement="骨龙"):
    return dict(kind=kind, span=span, original=original, replacement=replacement)


def remembered(*records, key="a"):
    return SimpleNamespace(studio_state={DECISIONS_KEY: {key: json.loads(json.dumps(records, ensure_ascii=False))}})


def test_an_ignored_word_stays_ignored_wherever_it_comes_from():
    row = {**line("a", 0, cue="a"), "base": "古龙来了"}
    project = remembered(decision_for(row, proposal()))
    assert is_ignored(project, row, proposal()) and is_ignored(project, row, proposal("ai")) and is_ignored(project, row, proposal("near", [0, 2]))
    assert not is_ignored(project, row, proposal("stutter")) and not is_ignored(project, row, proposal(span=(1, 3))) and not is_ignored(project, row, proposal(replacement="古隆"))
    assert not is_ignored(project, {**row, "base": "古龙来了吗"}, proposal())                                  # 文字變了要重新問
    assert not is_ignored(project, {**row, "target": target("a", "translation")}, proposal())
    assert is_ignored(remembered("壞掉的", 3, decision_for(row, proposal())), row, proposal())


@pytest.mark.parametrize("state", [None, {}, {DECISIONS_KEY: []}, {DECISIONS_KEY: {"a": "x"}}, {DECISIONS_KEY: {"a": [None]}}, {DECISIONS_KEY: {"b": []}}])
def test_a_damaged_list_of_ignored_words_hides_nothing(state):
    assert not is_ignored(SimpleNamespace(studio_state=state), line("a", 0, cue="a"), proposal())


def test_an_old_decision_counts_for_the_original_line_only():
    row = line("a", 0, cue="a")
    old = {key: value for key, value in decision_for(row, proposal()).items() if key != "target"}
    assert is_ignored(remembered(old), row, proposal())
    for other in (target("a", "translation"), target("a", storage="track", track="T2")):
        moved = {**row, "target": other}
        assert not is_ignored(remembered({**old, "text_sha": decision_for(moved, proposal())["text_sha"]}), moved, proposal())


# --- 完整的詞 ---------------------------------------------------------------

@pytest.mark.parametrize("before, after, whole", [("古龙", "骨龙", True), ("古", "骨", False), ("古龙", "骨", False), ("古", "骨龙", False), ("古，", "骨！", False), ("A1", "B2", True), (None, "骨龙", False)])
def test_a_term_has_at_least_two_letters_on_both_sides(before, after, whole):
    assert full_word_pair(before, after) is whole


def test_a_single_changed_letter_grows_to_the_word_it_stands_in():
    resolver = TermResolver(snapshot_from_pairs([("今夕", "今汐"), ("古龙", "骨龙")]))
    text = "今夕见到了古龙"
    for at, new, span, word in ((1, "汐", (0, 2), "今汐"), (5, "骨", (5, 7), "骨龙")):
        hit = normalize_occurrence(TextOccurrence("id", 0, text[at], new, (at, at + 1), source="local_confirmed"), text, resolver)
        assert (hit.span, hit.original, hit.replacement) == (span, text[span[0]:span[1]], word)
    assert normalize_occurrence(TextOccurrence("id", 0, "夕", "西", (1, 2), source="local_confirmed"), text, resolver) is None      # 不是詞庫裡的改法
    assert normalize_occurrence(TextOccurrence("id", 0, "汐", "夕", (1, 2), source="local_confirmed"), text, resolver) is None      # 那裡已經不是這個字


# --- 校對紀錄 ---------------------------------------------------------------

def reviewed():
    issue = dict(kind="ai", span=(0, 2), original="古龙", replacement="骨龙", checked=True, default=False, reason="同音", options=("骨龙", "骨隆"), evidence="原音", context=("前", "後"),
                 ai_generated=True, reviewed=True, provenance={"model": "m", "at": (1, 2)}, hit=object())
    return {**line("a", 0, cue="a"), "base": "古龙来了", "origin": "古龙来了啊", "issues": [issue], "review_retained": True}


def test_a_review_comes_back_exactly_after_reopening():
    project, row = SimpleNamespace(studio_state={}), reviewed()
    record = row_record(row)
    put_records(project, {"a": record})
    record["issues"][0]["reason"] = "事後亂改"                                                                    # 存進去的是自己的一份
    project.studio_state = json.loads(json.dumps(project.studio_state, ensure_ascii=False))
    fresh = {**line("a", 0, cue="a"), "base": "現在的文字", "origin": "現在的文字", "issues": [dict(proposal(), proposal_id="別的")]}
    assert restore_row(project, fresh) == "古龙来了" and fresh["origin"] == "古龙来了啊" and fresh["review_retained"] and not fresh["review_dismissed"]
    (issue,) = fresh["issues"]
    want = reviewed()["issues"][0]
    assert {key: issue[key] for key in want if key not in ("hit", "provenance")} == {key: value for key, value in want.items() if key not in ("hit", "provenance")}
    assert issue["provenance"] == {"model": "m", "at": [1, 2]} and issue["hit"] is None and issue["proposal_id"]
    issue["provenance"]["model"] = "改了"
    assert review_state(project)["rows"]["a"]["issues"][0]["provenance"]["model"] == "m"


def test_a_review_of_another_layer_or_a_broken_one_is_not_used():
    project = SimpleNamespace(studio_state={})
    put_records(project, {"a": row_record(reviewed()), "b": None})
    assert restore_row(project, {**line("a", 0, cue="a", layer="translation"), "origin": ""}) is False
    assert restore_row(project, {**line("a", 0, cue="a"), "target": None, "origin": ""}) is False and restore_row(project, {**line("z", 0, cue="z"), "origin": ""}) is False
    project.studio_state["glossary_proofread_review"]["rows"]["a"]["issues"][:0] = [None, {"kind": "ai"}]
    row = {**line("a", 0, cue="a"), "origin": ""}
    assert restore_row(project, row) and len(row["issues"]) == 1


def test_saving_one_review_leaves_the_others_alone():
    project = SimpleNamespace(studio_state={})
    first, second = row_record(reviewed()), {**row_record(reviewed()), "cue_id": "b"}
    put_records(project, {"a": first, "b": second})
    kept, round_id = copy.deepcopy(review_state(project)["rows"]["b"]), review_state(project)["round_id"]
    put_records(project, {"a": None})
    assert review_state(project)["rows"] == {"b": kept} and review_state(project)["round_id"] == round_id and round_id
    assert review_state(SimpleNamespace(studio_state=None))["rows"] == {} and review_state(SimpleNamespace(studio_state={"glossary_proofread_review": {"version": 2, "rows": {"x": 1}}}))["rows"] == {}
