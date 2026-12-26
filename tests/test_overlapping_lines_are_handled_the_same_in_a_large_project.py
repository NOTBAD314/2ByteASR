"""兩個人說話有一點重疊時，前一句會提早讓位。大工程的快速路徑和一般路徑，每一種修改之後都要讓得一模一樣。"""
import copy
import random

import pytest

from tests.test_a_quick_edit_equals_the_ordinary_one import app, differences, make, same, written  # noqa: F401
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.document_read import read_cue_by_id, root_of
from twobyteasr.projects.studio_project import save_project
from twobyteasr.timeline import studio_commands as commands
from twobyteasr.timeline.caption_source_receipts import initialize_recognition_receipts


def film(count=90, seed=5, from_studio=True):
    """甲乙輪流說；每五句就有一句的尾巴伸進下一個人的句子裡 80～190 毫秒。工作室發起的辨識會多記下每句取自素材哪一段。"""
    project = recognised(seed, count)
    for name in ("translations", "translation_records"):
        project.generation_metadata.pop(name)
    if from_studio:
        initialize_recognition_receipts(project, copy.deepcopy(project))
        project.render_settings.pop("_cue_domain")                                               # 第一次在工作室打開時才換算
    return project


@pytest.fixture
def pair(tmp_path):
    path = save_project(film(), tmp_path / "work.2byteproj")
    return opened(path), opened(path, managed=False)


def edit(project, kind, key, amount):
    if kind == "text":
        return commands.SetCueFieldsCommand(project, key, {"text": read_cue_by_id(project, key).text[:-1] + f"改{amount}"}, "編輯字幕")
    if kind == "short":
        return commands.SetCueFieldsCommand(project, key, {"text": "嗯"}, "編輯字幕")
    return make(project, kind, key, amount)


def changed(project, start):
    """和一開始不同的地方；「外觀改過幾次」只是計數，復原後不會倒退。"""
    return [row for row in differences(written(project), start) if not row[0].endswith("/appearance_generation")]


def shortened(project):
    return {cue["id"]: cue["transform"]["display_handoff"]["successor_id"] for cue in written(project)["cues"] if cue["transform"].get("display_handoff")}


def test_the_material_really_has_lines_that_give_way(pair):
    quick, plain = pair
    same(quick, plain)
    assert len(shortened(quick)) >= 5 and root_of(quick) is not None


DRIFT = "已知缺陷：會讓位的字幕移動或拉尾巴後復原，長度和原本不同，逐字時間被當成裁切而沒有移回來"
STALE = "已知缺陷：大工程裡接在後面的字幕被刪掉或換到同一個人之後，前一句還是維持縮短，和一般工程不同"
BLIND = "已知缺陷：修改離得很近的前一句時，只看得到附近 200 毫秒，看不到後面接的那句，讓位就被取消"
WRONG = {("move", "giving"): DRIFT, ("tail", "giving"): DRIFT, ("track", "giving"): STALE, ("delete", "taking"): STALE, ("add", "before"): BLIND}


def at(kind, part):
    reason = WRONG.get((kind, part))
    return pytest.param(kind, part, marks=pytest.mark.xfail(strict=True, reason=reason) if reason else ())


@pytest.mark.parametrize("kind, part", [at(kind, part) for part in ("giving", "taking", "before", "after")
                                        for kind in ("text", "short", "move", "head", "tail", "track", "delete", "add")])
def test_one_edit_beside_a_line_that_gives_way(pair, kind, part):
    quick, plain = pair
    start, (giving, taking) = written(quick), sorted(shortened(quick).items(), key=lambda row: int(row[0][1:]))[3]
    number = {"giving": int(giving[1:]), "taking": int(taking[1:]), "before": int(giving[1:]) - 1, "after": int(taking[1:]) + 1}[part]
    for amount in (-90, 70):
        pairs = [edit(project, kind, f"c{number}", amount) for project in pair]
        for command in pairs:
            command.redo()
        same(quick, plain)
        assert changed(quick, start)
        for command in pairs:
            command.undo()
        same(quick, plain)
        assert not changed(quick, start)


@pytest.mark.parametrize("seed", range(5))
def test_a_long_session_beside_overlaps(pair, seed):
    """避開上面已知會出錯的幾種組合，其餘任意混著改，兩邊每一步都一樣，全部復原後回到原樣。"""
    quick, plain = pair
    pick, done, before = random.Random(seed), [], written(quick)
    rows = shortened(quick)
    giving, taking = {int(key[1:]) for key in rows}, {int(key[1:]) for key in rows.values()}
    allowed = [("text", giving), ("short", giving), ("head", giving), ("delete", giving), ("text", taking), ("short", taking),
               ("text", {n - 1 for n in giving}), ("short", {n - 1 for n in giving}), ("text", {n + 1 for n in taking}),
               ("delete", {n + 1 for n in taking}), ("add", taking)]
    for _step in range(20):
        kind, numbers = pick.choice(allowed)
        key, amount = f"c{pick.choice(sorted(numbers))}", pick.choice([-150, -60, 25, 110])
        present = {cue.id for cue in plain.cues}
        if key not in present or kind == "add" and f"new-{key}" in present:
            continue
        try:
            second = edit(plain, kind, key, amount)
        except ValueError:
            with pytest.raises(ValueError):
                edit(quick, kind, key, amount)
            continue
        first = edit(quick, kind, key, amount)
        first.redo()
        second.redo()
        done.append((first, second))
        same(quick, plain)
    assert len(done) >= 10 and changed(quick, before)
    for pairs in reversed(done):
        for command in pairs:
            command.undo()
    same(quick, plain)
    assert not changed(quick, before)


def first_word(project, key):
    return written(project)["state"]["caption_timeline"]["instances"][key]["words"][0]["start_ms"]


@pytest.mark.parametrize("managed", [True, False], ids=["quick", "ordinary"])
@pytest.mark.parametrize("which", ["alone", pytest.param("giving", marks=pytest.mark.xfail(strict=True, reason=DRIFT + "；每復原再重做一次就多偏一次，而且會存進工程檔"))])
def test_the_words_stay_on_the_voice_however_often_a_move_is_undone(tmp_path, which, managed):
    project = opened(save_project(film(), tmp_path / "work.2byteproj"), managed=managed)
    giving = sorted(shortened(project), key=lambda key: int(key[1:]))[3]
    key = giving if which == "giving" else f"c{int(giving[1:]) - 2}"
    start = first_word(project, key)
    command = edit(project, "move", key, 70)
    for _ in range(3):
        command.redo()
        assert first_word(project, key) == start + 70
        command.undo()
        assert first_word(project, key) == start


@pytest.mark.parametrize("managed", [True, False], ids=["quick", "ordinary"])
@pytest.mark.parametrize("gap", [250, pytest.param(150, marks=pytest.mark.xfail(strict=True, reason=BLIND + "，兩個人的字幕又疊在一起；復原也不會恢復"))])
def test_correcting_the_line_before_leaves_who_gives_way_alone(tmp_path, gap, managed):
    project = film()
    giving, successor = sorted(shortened(opened(save_project(project, tmp_path / "first.2byteproj"))).items(), key=lambda row: int(row[0][1:]))[3]
    rows = {cue.id: cue for cue in project.cues}
    before = f"c{int(giving[1:]) - 1}"
    rows[before].end_ms = rows[giving].start_ms - gap
    project = opened(save_project(project, tmp_path / "work.2byteproj"), managed=managed)
    assert shortened(project)[giving] == successor
    command = edit(project, "text", before, 1)
    for step in (command.redo, command.undo):
        step()
        assert shortened(project).get(giving) == successor


@pytest.mark.xfail(strict=True, reason="已知缺陷：首頁辨識的工程沒有記下取自素材哪一段，修改時重算讓位會一律當作不確定，前一句又變長；復原也不會縮回去，要重開工程才恢復")
@pytest.mark.parametrize("managed", [True, False], ids=["quick", "ordinary"])
@pytest.mark.parametrize("kind", ["text", "add"])
def test_undoing_an_edit_brings_back_who_gives_way_also_for_a_project_from_the_home_page(tmp_path, kind, managed):
    project = opened(save_project(film(from_studio=False), tmp_path / "home.2byteproj"), managed=managed)
    start, giving = written(project), sorted(shortened(project), key=lambda key: int(key[1:]))[3]
    command = edit(project, kind, giving, 70)
    command.redo()
    command.undo()
    assert not changed(project, start)
