"""詞庫與校對頁：兩個人同時改、存檔中又改、合併與刪除之後，確認過的寫法和待處理的建議都不能少，也不能混。"""
import json
import threading
from types import SimpleNamespace

import pytest

import subtitle_core as legacy
from tests.test_glossary_proofread import _close, _library, _page, _row, _save, _wait, _wait_saved
from twobyteasr.glossary import domain_terms, multilingual_terms as names, term_editing
from twobyteasr.glossary.glossary_learning import GlossaryLearningStore
from twobyteasr.glossary.project_entity_confirmations import confirmation_receipt, confirmed_entity_occurrences
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project
from twobyteasr.recognition.transcript_data import SpeechSegment

LIBRARY = "測試庫"


@pytest.fixture
def book(tmp_path, monkeypatch):
    path = tmp_path / "learned.json"
    path.write_text(json.dumps({"version": 1, "games": {LIBRARY: {"game": LIBRARY, "revision": 5, "mappings": []}}}, ensure_ascii=False), "utf-8")
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(path))
    monkeypatch.setattr(legacy, "load_game_profiles", lambda: {})
    return lambda library=LIBRARY: json.loads(path.read_text("utf-8"))["games"][library]


def kept(library=LIBRARY):
    return {row["id"]: row for row in names.read_concepts(legacy, library)}


# ---- 多語言詞庫 ------------------------------------------------------------------------------------------

def test_an_old_draft_does_not_overwrite_what_someone_else_saved(book):
    opened = names.save_concept(legacy, LIBRARY, names.concept("雷電將軍", "zh-TW"))
    names.save_concept(legacy, LIBRARY, {**opened, "description": "別人寫的說明"}, expected=opened)
    with pytest.raises(ValueError, match="已在别处修改"):
        names.save_concept(legacy, LIBRARY, {**opened, "description": "我的舊草稿"}, expected=opened)
    assert kept()[opened["id"]]["description"] == "別人寫的說明"


def test_removing_several_words_counts_every_one(book):
    rows = [names.save_concept(legacy, LIBRARY, names.concept(word)) for word in ("甲詞", "乙詞", "丙詞", "丁詞")]
    before = book()["revision"]
    assert names.delete_concepts(legacy, LIBRARY, [row["id"] for row in rows[:3]]) == 3
    assert book()["revision"] == before + 3 and list(kept()) == [rows[3]["id"]]


def test_joining_two_entries_of_one_name_keeps_all_that_is_known():
    first, second = names.concept("雷電", "zh"), names.concept("雷電", "zh")
    first["names"]["zh-Hans"] = names.name_record("雷電", confirmed=False, sources=["wiki"], mishearings=["雷店"])
    second["names"]["zh-Hans"] = names.name_record("雷電", confirmed=True, sources=["wiki", "官網"], mishearings=["雷店", "累電"])
    first["candidates"], second["candidates"] = {"en": [{"name": "Raiden"}]}, {"en": [{"name": "Raiden"}, {"name": "Ei"}], "ja": [{"name": "雷電"}]}
    for one, other in ((first, second), (second, first)):
        merged = names.merge_concepts(one, other)
        name = merged["names"]["zh-Hans"]
        assert names.is_confirmed(name) and sorted(name["sources"]) == ["wiki", "官網"] and sorted(name["mishearings"]) == ["累電", "雷店"]
        assert sorted(row["name"] for row in merged["candidates"]["en"]) == ["Ei", "Raiden"] and merged["candidates"]["ja"] == [{"name": "雷電"}]


def test_a_name_taken_over_from_another_library_says_where_it_came_from(book):
    other = "另一庫"
    legacy.add_learned_mapping(LIBRARY, "雷店", "雷電", origin="手动")
    mine, = kept().values()
    theirs = names.concept("Raiden", "en")
    theirs["legacy_keys"] = [["raidn", "Raiden"]]
    names.save_concept(legacy, other, theirs)
    names.link_concepts(legacy, LIBRARY, mine["id"], theirs["id"], source_library=other)
    joined = kept()[mine["id"]]
    assert set(joined["names"]) == {*mine["names"], "en"} and joined["legacy_keys"] == mine["legacy_keys"] != []
    assert joined["copied_from"] == [dict(library_id=other, concept_id=theirs["id"])]
    assert theirs["id"] in kept(other), "只是拿過來用，原來那邊不能少"
    policy = names.hydrate_policy({"concept_library_ids": [LIBRARY]}, legacy)
    assert [row["revision"] for row in policy["libraries"] if row.get("shared_concepts")] == [book()["revision"]]


def test_deleting_one_language_keeps_the_others(book):
    entry = names.concept("雷電", "zh")
    entry["names"]["en"] = names.name_record("Raiden")
    names.save_concept(legacy, LIBRARY, entry)
    from twobyteasr.glossary.terminology import snapshot_glossaries
    record = next(row for row in term_editing.library_terms(snapshot_glossaries(legacy, (LIBRARY,))) if row.canonical == "Raiden")
    edit = term_editing.edit_term(legacy, record, delete=True)
    assert set(kept()[entry["id"]]["names"]) == {"zh-Hans"}
    edit.undo(legacy)
    assert set(kept()[entry["id"]]["names"]) == {"zh-Hans", "en"}


# ---- 學習到的修改 ----------------------------------------------------------------------------------------

def learned(tmp_path, *pairs, **options):
    store = GlossaryLearningStore(tmp_path / "learning.json")
    for before, after, token in pairs:
        store.record_manual_edit(before, after, token=token, **options)
    return store


def test_a_candidate_that_was_dealt_with_cannot_be_edited_back(tmp_path):
    store = learned(tmp_path, ("星见鸦很强", "星见雅很强", "一"), ("芙宁那来了", "芙宁娜来了", "二"))
    done, open_ = (next(row for row in store.pending() if row["corrected_term"] == word) for word in ("星见雅", "芙宁娜"))
    assert store.ignore([done["id"]]) == 1
    with pytest.raises(ValueError, match="已处理"):
        store.edit_candidate(done["id"], "星见鸦", "星见雅", "g1")
    store.edit_candidate(open_["id"], "福宁那", "芙宁娜", "g1")
    row, = store.pending()
    assert (row["original_term"], row["corrected_term"], row["glossary_id"]) == ("福宁那", "芙宁娜", "g1")
    later = learned(tmp_path, ("甲乙丙来了", "甲乙丁来了", "三"))
    for other in [row for row in later.pending() if row["id"] != open_["id"]]:
        with pytest.raises(ValueError, match="已有相同候选"):
            later.edit_candidate(other["id"], "福宁那", "芙宁娜", "g1")


def test_taking_back_one_of_two_edits_leaves_one_record_of_the_decision(tmp_path):
    store = learned(tmp_path, ("星见鸦很强", "星见雅很强", "一"), ("星见鸦来了", "星见雅来了", "二"))
    row, = store.pending()
    store.ignore([row["id"]])
    assert store.revert_evidence_tokens(["一"]) == ["一"]
    assert [(entry["id"], entry["status"], list(entry["evidences"])) for entry in store.load()["candidates"]] == [(row["id"], "ignored", ["二"])]


# ---- 本片確認 --------------------------------------------------------------------------------------------

def film(*texts):
    made = SubtitleProject(StudioMedia("片.mp4", fingerprint="f", duration_ms=60_000), cues=[StudioCue(f"c{number}", number * 1000, number * 1000 + 900, text) for number, text in enumerate(texts)])
    made.validate()
    return made


@pytest.mark.parametrize("alias, canonical", [("", "S0pp"), ("So", "  "), ("So", "So"), (" So ", "So")])
def test_a_confirmation_needs_two_different_spellings(alias, canonical):
    with pytest.raises(ValueError):
        confirmation_receipt(film("So来了"), alias, canonical, ["c0"])


def test_damaged_confirmations_are_skipped_and_hits_point_at_their_line():
    project = film("前面", "So来了")
    good = confirmation_receipt(project, "So", "S0pp", ["c1"])
    project.generation_metadata["glossary_review_jobs"] = [{**good, "aliases": [None, 7, "", "So"]}, {**good, "canonical": None}, "壞掉的一筆"]
    hit, = confirmed_entity_occurrences(project)
    assert (hit.cue_id, hit.start_ms, hit.original, hit.replacement) == ("c1", 1000, "So", "S0pp")


# ---- 校對頁 ----------------------------------------------------------------------------------------------

@pytest.fixture
def opened(tmp_path):
    pages = []

    def open_(name, lines, *pairs, snapshot=None, library=True):
        identity = _library(name, *pairs) if library else None
        path = _save(tmp_path, "p", [(f"c{number}", number * 1000, number * 1000 + 900, text) for number, text in enumerate(lines)], glossary_ids=[identity] if identity and snapshot is None else [], snapshot=snapshot(identity) if snapshot else None)
        page = _page()
        pages.append(page)
        page.open_task(str(path), load_project(path))
        assert _wait(page)
        return page, path
    yield open_
    for page in pages:
        _close(page)


def saved(path):
    return [cue.text for cue in load_project(path).cues]


@pytest.mark.parametrize("leaving", [False, True], ids=["staying", "leaving the page"])
def test_an_edit_made_while_the_file_is_being_written_is_saved_too(opened, monkeypatch, leaving):
    from twobyteasr.projects import studio_project
    page, path = opened("存檔中又改", ["第一句", "第二句"], library=False)
    gate, writing, real, seen = threading.Event(), threading.Event(), studio_project.save_project, []

    def slow(*arguments, **options):
        writing.set()
        assert gate.wait(20)
        return real(*arguments, **options)
    monkeypatch.setattr(studio_project, "save_project", slow)
    page.saving_changed.connect(lambda pending, _path, error: seen.append((pending, error)))
    page._edit_committed("c0", "第一次改")
    page._save_timer.stop()
    page._save_now()
    assert writing.wait(20)
    page._edit_committed("c1", "存檔時又改")
    page._save_timer.stop()
    page._save_now()                                    # 前一次還沒寫完
    gate.set()
    assert page._flush_save() if leaving else _wait_saved(page)
    assert saved(path) == ["第一次改", "存檔時又改"] and page._save_thread is None and not page._save_again
    if not leaving:
        assert seen[-1] == (False, "") and (False, "") not in seen[:-1], "全部寫完才說存好了"


def test_a_failed_write_says_so_and_the_next_one_succeeds(opened, monkeypatch):
    from twobyteasr.projects import studio_project
    page, path = opened("寫不進去", ["第一句"], library=False)
    seen, real = [], studio_project.save_project
    page.saving_changed.connect(lambda pending, where, error: seen.append((pending, where, error)))

    def full(*_arguments, **_options):
        raise OSError("磁碟已滿")
    monkeypatch.setattr(studio_project, "save_project", full)
    page._edit_committed("c0", "改好了")
    assert _wait_saved(page)
    assert seen[-1][:2] == (False, str(path)) and "磁碟已滿" in seen[-1][2] and "磁碟已滿" in page.status_label.text()
    assert saved(path) == ["第一句"] and page._rows[0]["base"] == "改好了"
    monkeypatch.setattr(studio_project, "save_project", real)
    page._save_now()
    assert _wait_saved(page) and saved(path) == ["改好了"] and seen[-1] == (False, str(path), "")


def test_replacing_touches_only_lines_that_hold_the_word(opened):
    page, path = opened("批量", ["古龙来了", "没有这个", "古龙又来了古龙"], library=False)
    page.start_batch_replace("古龙", "骨龙")
    plan = page.replace_plan("project")
    assert plan["values"] == {"c0": "骨龙来了", "c2": "骨龙又来了骨龙"} and (plan["hits"], plan["captions"]) == (3, 2)


def test_the_menu_speaks_about_the_proposal_under_the_mouse(opened, monkeypatch):
    page, _path = opened("右鍵", ["古龙和白鹤"], ("骨笼", "骨龙"), ("古龙", "骨龙"), ("白鹤", "百合"))
    shown = []
    monkeypatch.setattr(page, "_show_menu", lambda menu, *_arguments: shown.append([action.text() for action in menu.actions()]))
    issues = _row(page, "c0")["issues"]
    for word, other in (("古龙", "白鹤"), ("白鹤", "古龙")):
        page._context_menu("c0", ("mark", "c0", next(index for index, issue in enumerate(issues) if issue["original"] == word)), None)
        text = "\n".join(shown[-1])
        assert f"批量替换「{word}」" in text and f"「{other}」" not in text and f"删掉误判别名「{word}」" in text


ONE_CHARACTER = pytest.mark.xfail(strict=True, reason="產品缺陷 36：斷詞不認得的名字（可丽 → 可莉）只剩下不同的那一個字，全片替換與「记住」都會用「丽 → 莉」")


@ONE_CHARACTER
def test_replacing_a_suggested_name_everywhere_leaves_other_words_alone(opened, monkeypatch):
    page, _path = opened("整個名字", ["看芙宁那来", "放在那边"], ("芙宁那", "芙宁娜"))
    shown = []
    monkeypatch.setattr(page, "_show_menu", lambda menu, *_arguments: shown.append([action for action in menu.actions() if "批量替换" in action.text()][0].trigger()))
    page._context_menu("c0", ("mark", "c0", 0), None)
    assert shown and page.replace_plan("project")["values"] == {"c0": "看芙宁娜来"}


@ONE_CHARACTER
def test_remembering_a_corrected_name_never_changes_other_words(opened):
    """把「可丽」改成「可莉」後按「记住」：下一次辨識用這個詞庫時，「美丽」要維持原樣。"""
    from twobyteasr.glossary.terminology import snapshot_glossaries
    page, _path = opened("記住的名字", ["我喜欢可丽"], ("古龙", "骨龙"))
    page._edit_committed("c0", "我喜欢可莉")
    page._remember("c0")
    library = snapshot_glossaries(legacy, (page._target_id(),))
    heard = [SpeechSegment(segment_id=number, start=number, end=number + 1, text=text, confidence=.9, words=[], speaker="S") for number, text in enumerate(["又见可丽", "这里真美丽"])]
    assert [segment.text for segment in names.apply_source_terms(heard, legacy, snapshot=library)] == ["又见可莉", "这里真美丽"]


def test_only_libraries_that_really_changed_are_named(opened):
    from twobyteasr.glossary.terminology import snapshot_glossaries
    second = _library("沒有變的庫", ("甲词", "乙词"))
    same = snapshot_glossaries(legacy, (second,)).libraries[0].revision
    page, _path = opened("變過的庫", ["古龙来了"], ("古龙", "骨龙"), snapshot=lambda identity: {"libraries": [{"id": identity, "name": "變過的庫", "revision": "older"}, {"id": second, "name": "沒有變的庫", "revision": same}]})
    assert "變過的庫" in page.library_note.text() and "沒有變的庫" not in page.library_note.text()


def test_a_library_that_is_gone_is_named(opened):
    page, _path = opened("還在的庫", ["古龙来了"], ("古龙", "骨龙"), snapshot=lambda identity: {"libraries": [{"id": identity, "name": "還在的庫", "revision": "older"}, {"id": "被刪的庫", "name": "被刪的庫", "revision": "1"}]})
    assert "找不到" in page.library_note.text() and "被刪的庫" in page.library_note.text()


def test_ignoring_several_lines_and_undoing_brings_all_proposals_back(opened):
    page, path = opened("整批忽略", ["古龙来了", "古龙又来", "古龙走了"], ("古龙", "骨龙"))
    waiting = lambda: [bool(page._unresolved(row)) for row in page._rows]
    assert waiting() == [True] * 3
    page._batch_selected = {"c0", "c1"}
    page._batch_ignore()
    assert waiting() == [False, False, True] and [row["base"] for row in page._rows] == ["古龙来了", "古龙又来", "古龙走了"]
    page._undo()
    assert _wait(page) and waiting() == [True] * 3
    state = page._live_project()[0].studio_state
    rows = (state.get("glossary_proofread_review") or {}).get("rows", {})
    assert not any(row.get("dismissed") for row in rows.values()) and not state.get("glossary_proofread_decisions")
    page._stack.redo()
    assert _wait(page) and waiting() == [False, False, True]


# ---- 聯網查證與依標題套用 --------------------------------------------------------------------------------

@pytest.mark.parametrize("profiles, title, found", [
    ({"甲": {"title_triggers": ["原神"]}, "乙": {"title_triggers": ["", "崩坏"]}}, "崩坏 实况 第一集", "乙"),
    ({"壞": ["不是資料"], "甲": {"title_triggers": ["原神"]}}, "原神实况", "甲"),
    ({"甲": {"title_triggers": [""]}, "乙": {"title_triggers": "原神"}}, "原神实况", ""),
    ({"甲": {"title_triggers": ["原神"]}}, "", "")])
def test_only_a_library_named_in_the_title_is_used(monkeypatch, profiles, title, found):
    monkeypatch.setattr(domain_terms, "load_game_profiles", lambda: profiles)
    assert domain_terms._title_matched_profile(title)[0] == found


@pytest.mark.parametrize("provider, transport, url, able", [
    ("deepseek", "http", "https://api.deepseek.com", True), ("deepseek", "http", "https://relay.example.com/v1", False),
    ("openai", "http", "https://api.deepseek.com", False), ("bailian", "http", "", True), ("openai", "grok_cli", "", True), ("bailian", "codex_cli", "", False)])
def test_searching_the_web_needs_a_service_that_can(provider, transport, url, able):
    assert domain_terms.transport_can_search(provider, transport, url) is able


def test_a_word_said_often_is_offered_with_how_often():
    texts = ["今天打星见雅", "星见雅很强", "再打星见雅", "没有别的"]
    segments = [SpeechSegment(segment_id=number, start=number, end=number + 1, text=text, confidence=.9, words=[], speaker="S") for number, text in enumerate(texts)]
    for segment in segments:
        segment.moss_text = segment.text
    rows = domain_terms.collect_stable_moss_term_candidates(segments, ["芙宁娜", "星见雅", "芙宁娜"])
    assert {row["term"]: row.get("moss_segment_count") for row in rows}["星见雅"] == 3
    assert [row["term"] for row in rows].count("芙宁娜") == 1 and [row["term"] for row in rows].count("星见雅") == 1
