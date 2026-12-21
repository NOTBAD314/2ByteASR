"""What the term library's one box reads out of anything typed or pasted (2026-12-21, draft 甲).

User: adding words was very troublesome; one box takes a word, a list, a guide, a table or a file,
shows what it understood, and remembers what is still ticked.
"""
from __future__ import annotations

import json

import pytest

import subtitle_core as legacy
from twobyteasr.glossary import glossary_words as gw


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(tmp_path / "terms.json"))
    monkeypatch.setattr(legacy, "load_game_profiles", lambda: {})
    monkeypatch.setattr(legacy, "save_runtime_game_history", lambda _name: None, raising=False)
    legacy.ensure_learned_content("鸣潮", "game")
    return legacy.resolve_glossary_identity("鸣潮") or "鸣潮"


def read(text, existing=()):
    return gw.read_words(text, existing)


def pairs(found):
    return [(word.target, list(word.heard)) for word in found.words]


@pytest.mark.parametrize("text, expected", [
    ("今汐", [("今汐", [])]),
    ("今夕 -> 今汐", [("今汐", ["今夕"])]),
    ("今夕→今汐", [("今汐", ["今夕"])]),
    ("今夕 => 今汐", [("今汐", ["今夕"])]),
    ("今夕=今汐", [("今汐", ["今夕"])]),
    ("声骸（生还、声海）", [("声骸", ["生还", "声海"])]),
    ("声骸(生还，声海)", [("声骸", ["生还", "声海"])]),
    ("今汐：今夕、金夕", [("今汐", ["今夕", "金夕"])]),
    ("守岸人、折枝、漂泊者", [("守岸人", []), ("折枝", []), ("漂泊者", [])]),
    ("守岸人，折枝，漂泊者", [("守岸人", []), ("折枝", []), ("漂泊者", [])]),
    ("守岸人 折枝 漂泊者", [("守岸人", []), ("折枝", []), ("漂泊者", [])]),
    ("- 守岸人\n- 折枝", [("守岸人", []), ("折枝", [])]),
    ("1. 守岸人\n2. 折枝", [("守岸人", []), ("折枝", [])]),
    ("Black Myth Wukong", [("Black Myth Wukong", [])]),
    ("漂泊者·男\nRe:Zero", [("漂泊者·男", []), ("Re:Zero", [])]),
    ("今汐（今夕）、长离（常离、长里）", [("今汐", ["今夕"]), ("长离", ["常离", "长里"])]),
    ("今汐（常听成：今夕、金夕）", [("今汐", ["今夕", "金夕"])]),
    ("The Lord of the Rings: The Return of the King", [("The Lord of the Rings: The Return of the King", [])]),
    ("今汐,今夕,角色", [("今汐", ["今夕"])]),
])
def test_the_ways_people_write_words(text, expected):
    assert pairs(read(text)) == expected


def test_one_word_written_twice_becomes_one_with_all_its_heard_spellings():
    assert pairs(read("今夕 -> 今汐\n金夕 -> 今汐\n今汐")) == [("今汐", ["今夕", "金夕"])]


def test_a_heading_that_names_no_category_is_no_word():
    found = read('# 角色\n今汐\n# 3.0 新内容\n折枝')
    assert [(word.target, word.category) for word in found.words] == [('今汐', '角色'), ('折枝', '其他')]


def test_the_heading_of_a_list_is_its_category():
    found = read("角色：今汐、长离、吟霖")
    assert pairs(found) == [("今汐", []), ("长离", []), ("吟霖", [])]
    assert {word.category for word in found.words} == {"角色"}


def test_a_guide_gives_the_names_in_quotes_and_says_how_many_lines_it_did_not_read():
    found = read("新版本来了，这次的主角是「今汐」，她的武器叫《时和岁稔》，大家记得先去做任务。\n"
                 "打本的时候注意看血条，别站太近，等她转身再输出就可以了，这样最稳。")
    assert pairs(found) == [("今汐", []), ("时和岁稔", [])]
    assert found.prose == 1 and found.unread == []


def test_prose_alone_reads_nothing_and_is_not_an_error():
    found = read("打本的时候注意看血条，别站太近，等她转身再输出就可以了，这样最稳。")
    assert found.words == [] and found.prose == 1


def test_a_line_that_means_nothing_is_kept_with_its_reason():
    found = read("今夕 ->\n今汐")
    assert pairs(found) == [("今汐", [])]
    assert len(found.unread) == 1 and found.unread[0].line == 1 and found.unread[0].reason


def test_the_answer_of_a_web_ai_has_explanations_not_heard_spellings():
    found = read('以下是《测试星海》的专有名词，供字幕纠错参考：\n\n# 《测试星海》术语表\n\n## 角色\n'
                 '- **艾琳娜**（主角，又名：小艾）：旅行者\n- 米娅（常见误听：米亚、蜜雅）\n\n'
                 '## 首领与敌人\n1. 深渊吞噬者：第一章 Boss\n\n本次更新里「晨光港」会开放。\n注意：以上来自官方网站。')
    words = {word.target: (word.heard, word.category) for word in found.words}
    assert words['艾琳娜'] == (['小艾'], '角色') or words['艾琳娜'] == ([], '角色')
    assert words['米娅'] == (['米亚', '蜜雅'], '角色')
    assert words['深渊吞噬者'] == ([], '怪物/Boss')
    assert '晨光港' in words and '测试星海' not in words
    assert found.prose and not found.unread


def test_a_table_with_named_columns():
    found = read("术语\t别名\t分类\n今汐\t今夕、金夕\t角色\n时和岁稔\t\t武器")
    assert pairs(found) == [("今汐", ["今夕", "金夕"]), ("时和岁稔", [])]
    assert found.words[0].category == "角色"


def test_a_word_file_the_program_saved_itself():
    text = json.dumps({"mappings": [{"from": "今夕", "to": "今汐", "category": "角色"},
                                    {"from": "今汐", "to": "今汐", "category": "角色"}]}, ensure_ascii=False)
    assert pairs(read(text)) == [("今汐", ["今夕"])]


def test_a_word_already_there_is_known_and_off():
    existing = [{"from": "今汐", "to": "今汐"}, {"from": "今夕", "to": "今汐"}]
    word = read("今夕 -> 今汐", existing).words[0]
    assert word.state == "known" and not word.on and not word.can_turn_on


def test_a_word_with_a_card_is_known_even_if_only_its_heard_spelling_was_saved():
    saved = [dict({'from': '光盒', 'to': '光合'}, category='技能')]
    for written in ('光合', '光合（光盒）'):
        word, = read(written, saved).words
        assert (word.state, word.on) == ('known', False), written
    word, = read('光合（光和）', saved).words
    assert word.on and word.heard == ['光和']


def test_a_new_heard_spelling_of_a_known_word_is_new():
    existing = [{"from": "今汐", "to": "今汐"}, {"from": "今夕", "to": "今汐"}]
    word = read("今汐（今夕、金夕）", existing).words[0]
    assert word.state == "new" and word.on and word.heard == ["金夕"]


def test_a_heard_spelling_that_belongs_to_another_word_is_left_out_and_said():
    existing = [{"from": "今夕", "to": "今昔"}]
    word = read("今汐（今夕、金夕）", existing).words[0]
    assert word.on and word.heard == ["金夕"] and "今昔" in word.note
    only = read("今夕 -> 今汐", existing).words[0]
    assert only.state == "clash" and not only.on and not only.can_turn_on and "今昔" in only.note


def test_one_character_words_start_off_and_can_be_turned_on():
    word = read("的 -> 地雷").words[0]
    assert word.state == "risky" and not word.on and word.can_turn_on and word.note


def test_choices_survive_more_typing():
    first = read("今汐、长离")
    first.words[0].on = False
    again = gw.keep_choices(first, read("今汐、长离、吟霖"))
    assert [(word.target, word.on) for word in again.words] == [("今汐", False), ("长离", True), ("吟霖", True)]


def test_words_written_as_lines_read_back_the_same():
    found = read("今夕 -> 今汐\n声骸（生还、声海）\nBlack Myth Wukong")
    assert pairs(read(gw.words_as_lines(found.words))) == pairs(found)


def test_a_file_is_shown_as_lines_a_person_can_read_and_keeps_its_categories():
    table = "术语\t别名\t分类\n今汐\t今夕、金夕\t角色\n时和岁稔\t\t武器"
    text, categories = gw.readable(table)
    assert text == "今汐（今夕、金夕）\n时和岁稔"
    again = gw.read_words(text, categories=categories)
    assert [(word.target, word.category) for word in again.words] == [("今汐", "角色"), ("时和岁稔", "武器/装备")] \
        or [(word.target, word.category) for word in again.words] == [("今汐", "角色"), ("时和岁稔", "武器")]
    assert gw.readable("今汐、长离") == ("今汐、长离", {})


# ---- remembering --------------------------------------------------------------------
def stored(library):
    return sorted((row["from"], row["to"]) for row in legacy.learned_mappings_for_game(library))


def test_remembering_writes_what_is_on_and_can_be_undone(library):
    found = read("今夕 -> 今汐\n长离、吟霖")
    found.words[2].on = False
    edit = gw.remember(legacy, library, found.words)
    assert edit.count == 2
    assert ("今夕", "今汐") in stored(library) and ("长离", "长离") in stored(library)
    assert not any(to == "吟霖" for _from, to in stored(library))
    edit.undo(legacy)
    assert stored(library) == []


def test_a_word_turned_on_although_it_is_risky_is_written(library):
    found = read("呀 -> 呀哈哈")
    found.words[0].on = True
    assert gw.remember(legacy, library, found.words).count == 1
    assert ("呀", "呀哈哈") in stored(library)


def test_a_library_with_a_language_of_its_own_gets_words_of_that_language(library):
    from twobyteasr.glossary import multilingual_terms as terms
    terms.set_default_language(legacy, library, "ja")
    edit = gw.remember(legacy, library, read("こんし（こんしー）").words)
    row = terms.read_concepts(legacy, library)[0]
    assert list(row["names"]) == ["ja"] and row["names"]["ja"]["mishearings"] == ["こんしー"]
    edit.undo(legacy)
    assert terms.read_concepts(legacy, library) == []


def test_a_new_heard_spelling_joins_the_word_that_is_there(library):
    from twobyteasr.glossary import multilingual_terms as terms
    gw.remember(legacy, library, read("今夕 -> 今汐").words)
    existing = legacy.learned_mappings_for_game(library)
    gw.remember(legacy, library, read("金夕 -> 今汐", existing).words)
    rows = terms.read_concepts(legacy, library)
    assert len(rows) == 1
    assert sorted(next(iter(rows[0]["names"].values()))["mishearings"]) == ["今夕", "金夕"]


def test_nothing_on_writes_nothing(library):
    found = read("今汐")
    found.words[0].on = False
    assert not gw.remember(legacy, library, found.words)
    assert stored(library) == []
