"""術語庫的輸入框：混著寫的清單、標題、表格、文章都要讀對；讀不出來的要說出來；再讀一次自己寫出的內容要一模一樣；按下「記住」寫進去、復原要拿得乾乾淨淨。內建詞和自己加的詞合成一張卡。"""
import copy
import json
import random

import pytest

import subtitle_core as legacy
from twobyteasr.glossary import glossary_words as box
from twobyteasr.glossary import library_words


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(tmp_path / "terms.json"))
    monkeypatch.setattr(legacy, "load_game_profiles", lambda: {})
    monkeypatch.setattr(legacy, "save_runtime_game_history", lambda _name: None, raising=False)
    legacy.ensure_learned_content("鸣潮", "game")
    return legacy.resolve_glossary_identity("鸣潮") or "鸣潮"


def seen(found):
    return [(word.target, word.heard, word.category) for word in found.words]


@pytest.mark.parametrize("text, expected", [
    ("# 角色\n今夕 -> 今汐\n折枝\n# 地点\n今州、瑝珑", [("今汐", ["今夕"], "角色"), ("折枝", [], "角色"), ("今州", [], "地点"), ("瑝珑", [], "地点")]),        # 帶箭頭的行也跟著標題分類
    ("角色：今汐（今夕）、折枝", [("今汐", ["今夕"], "角色"), ("折枝", [], "角色")]),
    ("今汐,今夕,角色\n折枝,折纸,地点", [("今汐", ["今夕"], "角色"), ("折枝", ["折纸"], "地点")]),
    ("今汐，今夕、角色", [("今汐", [], "其他"), ("今夕", [], "其他"), ("角色", [], "其他")]),                                                             # 有頓號就是清單，不是表格
    ("今汐（今夕、今西）、长离（长里）", [("今汐", ["今夕", "今西"], "其他"), ("长离", ["长里"], "其他")]),
    ("【角色】\n今汐\n**地点**\n今州\n角色：\n折枝", [("今汐", [], "角色"), ("今州", [], "地点"), ("折枝", [], "角色")]),
    ("今汐：今汐、今夕", [("今汐", ["今夕"], "其他")]),
    ("Rover\nBlack Myth Wukong\nJinhsi -> Jin Hsi", [("Rover", [], "其他"), ("Black Myth Wukong", [], "其他"), ("Jin Hsi", ["Jinhsi"], "其他")]),
    ("守岸人 折枝", [("守岸人", [], "其他"), ("折枝", [], "其他")]),
    ("・今汐\n• 折枝\n(3) 长离\n4）今州", None),
])
def test_mixed_ways_of_writing(text, expected):
    found = box.read_words(text)
    if expected is None:
        assert {"折枝", "长离", "今州"} <= {word.target for word in found.words}
    else:
        assert seen(found) == expected
    assert not found.unread


def test_running_text_gives_only_the_quoted_names():
    found = box.read_words("今天我们来介绍「今汐」，她的武器是《时和岁稔》。\n大家好，欢迎来到我的频道！\n接下来去打怪，然后回城，再升级。\n折枝")
    assert [word.target for word in found.words] == ["今汐", "时和岁稔", "折枝"] and found.prose == 2


def test_known_and_clashing_words_are_told_apart_and_off():
    existing = [{"from": "今夕", "to": "今汐"}, {"from": "今汐", "to": "今汐"}, {"from": "生还", "to": "声骸"}]
    words = {word.target: word for word in box.read_words("今夕 -> 今汐\n生还 -> 生骸\n折枝\n金夕 -> 今汐", existing).words}
    assert (words["今汐"].state, words["今汐"].on, words["今汐"].heard) == ("new", True, ["金夕"])                                                       # 只記還沒有的聽法
    assert (words["生骸"].state, words["生骸"].on) == ("clash", False) and words["生骸"].note and words["折枝"].on
    only = box.read_words("今汐", existing).words[0]
    assert (only.state, only.on, only.can_turn_on) == ("known", False, False)


def test_a_tick_the_user_took_away_stays_away_while_typing():
    before = box.read_words("折枝\n长离")
    before.words[0].on = False
    now = box.keep_choices(before, box.read_words("折枝\n长离\n今州"))
    assert [(word.target, word.on) for word in now.words] == [("折枝", False), ("长离", True), ("今州", True)]
    assert [word.on for word in box.keep_choices(None, box.read_words("折枝")).words] == [True]


@pytest.mark.parametrize("seed", range(4))
def test_words_written_as_lines_are_read_back_the_same(seed):
    pick = random.Random(seed)
    names = ["今汐", "折枝", "长离", "声骸", "Black Myth Wukong", "Re:Zero", "漂泊者·男", "C++", "A、B", "角色", "1.5版本", "今汐（觉醒）", "神乐=神楽"]
    heard = ["今夕", "折纸", "常离", "生还", "wu kong", "A、C", "x=1", "金夕"]
    for _ in range(80):
        targets = pick.sample(names, pick.randint(1, 5))
        left = pick.sample(heard, len(heard))                                                                 # 一個聽法只屬於一個詞，否則是衝突
        words = [box.Word(target, [left.pop() for _ in range(pick.randint(0, min(3, len(left))))]) for target in targets]
        again = box.read_words(box.words_as_lines(words))
        kept = {word.target: word.heard for word in again.words}
        for word in words:
            if not word.heard and word.target not in kept:
                continue
            assert kept.get(word.target) == word.heard, (word, box.words_as_lines(words))


@pytest.mark.parametrize("heard, target", [
    ("夜归", "「夜归」"),
    pytest.param("夜归人之歌", "「夜归」", marks=pytest.mark.xfail(strict=True, reason="已知缺陷：整行超過 16 字且詞本身帶「」或《》時，被當成文章，只取引號裡的字，聽成的寫法整個不見")),
    pytest.param("夜归人", "《夜归人》第二季大结局篇", marks=pytest.mark.xfail(strict=True, reason="已知缺陷：同上，連詞本身都被改掉")),
])
def test_a_dropped_table_keeps_names_that_have_quotes_in_them(heard, target):
    table = f"from\tto\n{heard}\t{target}\n"
    assert seen(box.read_words(table)) == [(target, [heard], "其他")]
    lines, _named = box.readable(table)                                                                         # 拖進來的檔案會先變成一行一行給人看
    assert seen(box.read_words(lines)) == [(target, [heard], "其他")]


def test_remembering_and_undoing_leaves_no_trace(library):
    legacy.replace_learned_terms(library, [{"from": "今夕", "to": "今汐"}]) if hasattr(legacy, "replace_learned_terms") else None
    before = copy.deepcopy(legacy.learned_mappings_for_game(library))
    found = box.read_words("折枝（折纸、这只）\n长离")
    found.words[1].on = False
    edit = box.remember(legacy, library, found.words)
    now = {(row["from"], row["to"]) for row in legacy.learned_mappings_for_game(library)}
    assert edit.count == 1 and {("折枝", "折枝"), ("折纸", "折枝"), ("这只", "折枝")} <= now and not any(target == "长离" for _source, target in now)
    assert not box.remember(legacy, library, found.words)                                                    # 再按一次沒有新東西
    edit.undo(legacy)
    assert legacy.learned_mappings_for_game(library) == before


# --- 卡片 -------------------------------------------------------------------

def reference(name, **extra):
    return dict(name=name, category="角色", source="內建", aliases=[], hidden=False, **extra)


def test_one_card_per_word():
    rows = library_words.cards_from_sources([{"from": "今夕", "to": "今汐"}, "壞的", {"from": "", "to": "长离"}],
                                            [reference("今汐"), reference("“今汐”"), reference("长离"), reference("「夜归」"), reference("“夜归”"), {**reference("藏起"), "hidden": True}, {**reference("折枝"), "aliases": ["折紙", "折枝", "a", "b", "c"]}], [])
    names = [row["target"] for row in rows]
    assert names[0] == "长离" and names.count("长离") == 1 and "今汐" not in names and len([name for name in names if "夜归" in name]) == 1
    by_name = {row["target"]: row for row in rows}
    assert by_name["藏起"]["status"] == "hidden" and by_name["藏起"]["actions"] == ("恢复",) and by_name["长离"]["status"] == "reference"
    assert by_name["折枝"]["term_text"] == "折枝（别名 折紙、a、b）" and "c" in by_name["折枝"]["searchable"]
    assert library_words.count_cards([*rows, {"status": "confirmed"}, {}]) == dict(total=len(rows) + 2, confirmed=1, reference=len(rows), hidden=1)


def test_every_heard_spelling_is_on_the_card_of_its_word():
    def row(source, target, **extra):
        return dict(status="confirmed", raw={}, source=source, target=target, term_text=target, searchable=source, tooltip=f"提示{source}", origin_labels=["手動"], **extra)
    plain = dict(status="reference", raw=None, source="州", target="州")
    rows = [row("今夕", "今汐"), plain, row("今汐", "今汐"), row("折枝", "折枝"), row("金夕", "今汐"), row("今夕", "今汐"), row("长里", "长离")]
    first, second, third, fourth = library_words.group_rows(rows)
    assert first["heard"] == ["今夕", "金夕"] and first["source"] == "今汐" and len(first["members"]) == 4 and first["term_text"] == "今汐（听成 今夕、金夕）"
    assert second is plain and third["heard"] == [] and third["members"] == [rows[3]] and fourth["heard"] == ["长里"]
    assert first["origin_labels"] == ["手動"] and first["tooltip"].splitlines() == ["提示今夕", "提示今汐", "提示金夕"]


def test_words_that_came_with_the_program_keep_their_aliases_and_category(tmp_path, monkeypatch):
    profile = {"terms": [None, {"canonical": ""}, {"canonical": "别处的"}, {"canonical": "今汐", "category": "character", "aliases": ["今夕", "今汐", "", "今夕"]}, {"canonical": "声骸", "category": "其他"}]}
    listed = tmp_path / "words.json"
    listed.write_text(json.dumps({"category": "item", "attribution": "官網", "entries": [None, {"name": ""}, {"name": "声骸", "aliases": ["生还"]}, {"name": "今汐"}, {"name": "没列出"}]}, ensure_ascii=False), encoding="utf-8")
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    monkeypatch.setattr(library_words, "profile_lexicon_paths", lambda *_: [str(broken), str(tmp_path / "不見了.json"), str(listed)])
    monkeypatch.setattr(library_words, "profile_of", lambda *_: profile)
    entries = library_words.reference_entries(legacy, "鸣潮", ["声骸", "今汐", "只有名字"], ["只有名字"])
    assert [entry["name"] for entry in entries] == sorted(["声骸", "今汐", "只有名字"])
    by_name = {entry["name"]: entry for entry in entries}
    assert by_name["今汐"] == dict(name="今汐", category="角色", source="官網", aliases=["今夕"], hidden=False) and by_name["声骸"]["category"] == "物品" and by_name["声骸"]["aliases"] == ["生还"]
    assert by_name["只有名字"] == dict(name="只有名字", category="其他", source="内置资料", aliases=[], hidden=True)
