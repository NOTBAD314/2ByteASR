"""只差一個字的名字：全片替換和「记住」要用整個名字，不能只用那一個字，不然別的詞也會被改掉。"""
import pytest

import subtitle_core as legacy
from tests.test_glossary_proofread import _close, _library, _page, _row, _save, _wait
from twobyteasr.glossary import multilingual_terms as names
from twobyteasr.glossary.glossary_proofread import single_replacement
from twobyteasr.glossary.terminology import snapshot_glossaries
from twobyteasr.projects.studio_project import load_project
from twobyteasr.recognition.transcript_data import SpeechSegment


@pytest.fixture
def opened(tmp_path):
    pages = []

    def open_(name, lines, *pairs):
        path = _save(tmp_path, "p", [(f"c{number}", number * 1000, number * 1000 + 900, text) for number, text in enumerate(lines)],
                     glossary_ids=[_library(name, *pairs)])
        page = _page()
        pages.append(page)
        page.open_task(str(path), load_project(path))
        assert _wait(page)
        return page
    yield open_
    for page in pages:
        _close(page)


def menu(page, monkeypatch, cue_id, word=None):
    """右鍵選單上的項目：{文字: 動作}。"""
    shown = []
    monkeypatch.setattr(page, "_show_menu", lambda menu, *_arguments: shown.append((menu, {action.text(): action for action in menu.actions()})))
    issues = _row(page, cue_id)["issues"]
    at = next(index for index, issue in enumerate(issues) if word in (None, issue["original"])) if issues else None
    page._context_menu(cue_id, ("mark", cue_id, at), None)
    page._kept_menu = shown[-1][0]
    return shown[-1][1]


def pick(actions, start):
    return next((action for text, action in actions.items() if text.startswith(start)), None)


@pytest.mark.parametrize("before, after, pair", [
    ("我喜欢可丽", "我喜欢可莉", ("可丽", "可莉")), ("又见可丽", "又见可莉", ("可丽", "可莉")), ("可丽很可爱", "可莉很可爱", ("可丽", "可莉")),
    ("丽可来了", "莉可来了", ("丽可", "莉可")), ("看芙宁那来", "看芙宁娜来", ("芙宁那", "芙宁娜")),
    ("今天和星见牙打", "今天和星见雅打", ("星见牙", "星见雅")), ("我见到小丽了", "我见到小莉了", ("小丽", "小莉")),
    ("你叫那西妲", "你叫纳西妲", ("那西妲", "纳西妲")), ("去打魔草巫灵吧", "去打魔草乌灵吧", ("魔草巫灵", "魔草乌灵")),
    ("古龙来了", "骨龙来了", ("古龙", "骨龙")), ("我喜欢Fuurina", "我喜欢Furina", ("Fuurina", "Furina"))])
def test_a_corrected_name_is_the_whole_name(before, after, pair):
    assert single_replacement(before, after) == pair


@pytest.mark.parametrize("before, after", [
    ("丽", "莉"), ("我喜欢丽", "我喜欢可莉"), ("喜欢莉", "喜欢可莉"), ("他是真的强", "她是真的强"), ("他强", "她强"), ("在不在", "再不在"),
    ("等级是5级", "等级是6级"), ("好，来", "好。来"), ("没丽", "没莉")])
def test_one_character_without_a_name_around_it_is_never_a_rule(before, after):
    """看不出是哪個名字：不提供全片替換，也不能記進詞庫。"""
    assert single_replacement(before, after) is None


@pytest.mark.parametrize("name, right, line", [("芙宁那", "芙宁娜", "看芙宁那来"), ("可丽", "可莉", "可丽来了"), ("星见牙", "星见雅", "和星见牙打"),
                                               ("魔草巫灵", "魔草乌灵", "去魔草巫灵家"), ("那西妲", "纳西妲", "你叫那西妲")])
def test_the_menu_offers_the_name_the_library_knows(opened, monkeypatch, name, right, line):
    others = ["放在那边", "这里真美丽", "拔牙好痛", "女巫来了", "往那西边走"]
    page = opened("菜單上的名字", [line, *others], (name, right))
    actions = menu(page, monkeypatch, "c0")
    assert pick(actions, f"批量替换「{name}」→「{right}」…（1 处") and pick(actions, f"把『{name} → {right}』加入词库")
    pick(actions, "批量替换").trigger()
    assert page.replace_plan("project")["values"] == {"c0": line.replace(name, right)}


@pytest.mark.parametrize("line, fixed, heard, after", [
    ("我喜欢可丽", "我喜欢可莉", ["又见可丽", "这里真美丽", "丽江"], ["又见可莉", "这里真美丽", "丽江"]),
    ("今天和星见牙打", "今天和星见雅打", ["星见牙来了", "拔牙好痛"], ["星见雅来了", "拔牙好痛"])])
def test_what_is_remembered_changes_the_name_and_nothing_else_later(opened, line, fixed, heard, after):
    page = opened("記住整個名字", [line], ("古龙", "骨龙"))
    page._edit_committed("c0", fixed)
    page._remember("c0")
    library = snapshot_glossaries(legacy, (page._target_id(),))
    segments = [SpeechSegment(segment_id=number, start=number, end=number + 1, text=text, confidence=.9, words=[], speaker="S") for number, text in enumerate(heard)]
    assert [segment.text for segment in names.apply_source_terms(segments, legacy, snapshot=library)] == after


def test_a_single_character_is_not_remembered(opened):
    page = opened("不記單字", ["他是真的强"], ("古龙", "骨龙"))
    before = snapshot_glossaries(legacy, (page._target_id(),)).libraries[0].revision
    page._edit_committed("c0", "她是真的强")
    page._remember("c0")
    assert not _row(page, "c0")["remembered"]
    assert snapshot_glossaries(legacy, (page._target_id(),)).libraries[0].revision == before
