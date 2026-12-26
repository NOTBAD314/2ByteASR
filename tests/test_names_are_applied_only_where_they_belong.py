"""詞庫：擋下的對應不能套用、該改的名字要改對、讀進來的詞不多也不少；以及辨識結束後不留下東西。"""
import copy
import threading

import pytest

import subtitle_core
from tests.test_multilingual_terms import multilingual, policy, store  # noqa: F401
from tests.test_recognition_ends_with_the_true_outcome import Run
from twobyteasr.glossary import domain_terms, glossary_autosave, glossary_words, multilingual_terms as names, smart_glossary, term_batch
from twobyteasr.glossary.terminology_support import unresolved_recall_gaps
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment


def said(number, text, **more):
    row = SpeechSegment(number, number * 2., number * 2. + 1.5, text, .9, [])
    for key, value in more.items():
        setattr(row, key, value)
    return row


@pytest.fixture
def running():
    with activate_runtime_context(RuntimeContext(task_language="zh", enable_domain_terms=True), legacy=subtitle_core):
        yield


# ---- 套用名稱 --------------------------------------------------------------------------------------------

def test_a_pair_the_library_forbids_is_never_applied(running, monkeypatch):
    """詞庫明說「這兩個不是同一個」，網路查證說可以也不能改。"""
    monkeypatch.setattr(domain_terms, "active_blocked_mapping_pairs", lambda: {("火绳", "火神")})
    pair = lambda a, b: {"from": a, "to": b, "source_ids": [1, 2], "apply_all": True}
    rows = [said(1, "点燃火绳枪"), said(2, "谜拟丘上场")]
    domain_terms.apply_global_domain_term_mappings(rows, [pair("火绳", "火神"), pair("谜拟丘", "谜拟Q")])
    assert [row.text for row in rows] == ["点燃火绳枪", "谜拟Q上场"]


@pytest.mark.parametrize("line", ["Alyria met Aria again", "Aria met Alyria again"], ids=["wrong name first", "right name first"])
def test_the_right_name_elsewhere_in_the_line_does_not_excuse_the_wrong_one(store, line):  # noqa: F811
    names.save_concept(store, "test", multilingual())
    assert [(row["source"], row["target"]) for row in names.target_rules(policy(store), "en", line)] == [("Alyria", "Aria")]


def test_a_wrong_spelling_inside_a_longer_right_name_is_left_alone(store):  # noqa: F811
    first, second = multilingual(), names.concept("艾莉莉亚城", "zh-Hans", category="地名")
    second["names"]["en"] = names.name_record("New Alyria City")
    for row in (first, second):
        names.save_concept(store, "test", row)
    rules = lambda text: [(row["source"], row["target"]) for row in names.target_rules(policy(store), "en", text, "艾莉娅来了", "zh")]
    assert rules("Alyria lives here") == [("Alyria", "Aria")] and rules("Welcome to New Alyria City") == []


def test_each_wrong_name_becomes_its_own_right_name(store):  # noqa: F811
    for word, right, wrong in (("艾莉娅", "Aria", "Alyria"), ("骨龙", "Bone Dragon", "Skull Drake"), ("守岸人", "Shorekeeper", "Shore Guard")):
        row = names.concept(word, "zh-Hans", category="角色")
        row["names"]["en"] = names.name_record(right, mistranslations=[wrong])
        names.save_concept(store, "test", row)
    frozen = policy(store)
    for source, text, expected in (("艾莉娅来了", "Alyria is here", ("Alyria", "Aria")), ("骨龙来了", "Skull Drake is here", ("Skull Drake", "Bone Dragon")),
                                   ("守岸人来了", "Shore Guard is here", ("Shore Guard", "Shorekeeper"))):
        assert [(row["source"], row["target"]) for row in names.target_rules(frozen, "en", text, source, "zh")] == [expected]
        (seen,) = names.target_candidates(frozen, "en", text)
        assert seen["name"] == expected[1] and seen["wrong_in_text"] == [expected[0]] and not seen["ambiguous"]


def test_a_doubtful_word_is_pointed_at_where_it_stands_now():
    """前面刪掉或加上了字，待確認的詞要標在新的位置上。"""
    before = "嗯嗯那个今天古龙首发"
    receipt = dict(input_text=before, recall_gaps=[dict(surface="古龙", spans=[[before.index("古龙"), before.index("古龙") + 2]])])
    for after in ("今天古龙首发", "嗯嗯那个就在今天古龙首发", before):
        (gap,) = unresolved_recall_gaps(receipt, "c1", after)
        assert [after[a:b] for a, b in gap["spans"]] == ["古龙"]
    assert unresolved_recall_gaps(receipt, "c1", "今天骨龙首发") == []


# ---- 讀進名稱 --------------------------------------------------------------------------------------------

def test_a_line_of_names_is_split_only_when_every_part_is_a_name():
    read = lambda text: [row["to"] for row in glossary_words._line(text, "其他")]
    assert read("守岸人 折枝 漂泊者") == ["守岸人", "折枝", "漂泊者"]
    assert read("初音未来 V4") == ["初音未来 V4"] and read("守岸人 折枝 V") == ["守岸人 折枝 V"]


def test_the_first_category_of_a_row_counts_and_other_words_are_other_spellings():
    rows = term_batch.parse_term_paste_line("今汐,角色,今夕,地点")
    assert {row["category"] for row in rows} == {"角色"} and {row["to"] for row in rows} == {"今汐"}
    assert [row["from"] for row in rows] == ["今汐", "今夕", "地点"]


def test_a_web_table_gives_each_name_once_and_one_letter_names_too():
    page = ("<h2>角色</h2><table><tr><td>今汐</td><td>五星</td></tr><tr><td>V</td><td>四星</td></tr><tr><td>今汐</td><td>重复</td></tr>"
            "<tr><td>折枝</td><td>五星</td></tr></table>")
    found = smart_glossary.StructuredWikiSource().collect("鳴潮", page)
    assert [row.term for row in found] == ["今汐", "V", "折枝"]


def test_marks_without_a_word_are_not_names():
    row = lambda term: smart_glossary.GlossaryCandidate(term=term, category="character", source="wiki", confidence=.6)
    assert [found.term for found in smart_glossary.build_candidates([row("今汐"), row("  "), row("折枝")], [row(""), row("守岸人")])] == ["今汐", "折枝", "守岸人"]


def test_a_new_name_is_learned_whole_at_the_very_start_of_a_line():
    pair = glossary_autosave._name_token_pair("芙宁那来了", "芙宁娜来了")
    assert pair == ("芙宁那", "芙宁娜")
    assert glossary_autosave._name_token_pair("今天的午饭", "今天的晚饭") is None


def test_names_heard_only_in_the_last_line_are_suggested_too(running, monkeypatch):
    listed = ["喵喵", "迪莫", "水蓝蓝", "魔力猫"]
    monkeypatch.setattr(domain_terms, "load_enabled_game_lexicon_names", lambda: (listed, [("宠物", 4, 4)]))
    rows = [said(1, "今天天气真好"), said(2, "我们先去吃饭"), said(3, "最后出场的是水蓝蓝呀")]
    assert "水蓝蓝" in domain_terms.select_relevant_game_lexicon_terms(rows)


def test_a_name_to_check_comes_with_the_lines_it_was_said_in():
    rows = [said(1, "我的迪莫很强"), said(2, "没有提到"), said(3, "迪莫快上"), said(4, "又是迪莫"), said(5, "还是迪莫")]
    (found,) = domain_terms.normalize_term_candidates([dict(term="迪莫", occurrences=4)], rows)
    assert [(row["id"], row["text"]) for row in found["contexts"]] == [(1, "我的迪莫很强"), (3, "迪莫快上"), (4, "又是迪莫")]


# ---- 校對決定 --------------------------------------------------------------------------------------------

def test_taking_back_ignored_rows_puts_every_row_back_as_it_was():
    from tests.test_bilingual_text_targets import make_project
    from twobyteasr.glossary.proofread_decisions import IgnoreProofreadRowsCommand
    from twobyteasr.glossary.proofread_retention import put_records, review_state
    project = make_project()
    ids = [cue.id for cue in project.cues[:3]]
    put_records(project, {cue_id: dict(retained=True, dismissed=False, note=cue_id) for cue_id in ids})
    before = copy.deepcopy(review_state(project)["rows"])
    command = IgnoreProofreadRowsCommand(project, {cue_id: [dict(state="ignored")] for cue_id in ids})
    for _ in range(3):
        command.redo()
        assert {key: (row["retained"], row["dismissed"]) for key, row in review_state(project)["rows"].items()} == {cue_id: (False, True) for cue_id in ids}
        command.undo()
        assert review_state(project)["rows"] == before


# ---- 辨識結束 --------------------------------------------------------------------------------------------

def test_a_second_run_leaves_as_little_behind_as_the_first(tmp_path, monkeypatch):
    """第一次開子程序時會啟動一條全程式共用的紀錄執行緒；之後每次辨識都不能再多留一條。"""
    alive = []
    for number in range(3):
        folder = tmp_path / str(number)
        folder.mkdir()
        run = Run(folder, monkeypatch, [("say", ("console", "開始")), ("journal", "completed"), ("result", 0), ("exit", 0)])
        assert run.result is not None and run.lines == [("stdout", "開始")]
        alive.append(threading.active_count())
    assert alive[1:] == alive[:1] * 2
