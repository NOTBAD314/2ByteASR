"""歷史記的是「第幾句」。字幕在歷史之外增減過以後，跳回去仍然要改到當時那一句，不能改到現在站在那個位置的另一句。

不經過歷史就增減字幕的有：不認識這份歷史的舊版、「撤回这条」、只重新辨識一條音軌。兩句的文字或樣式剛好相同時，
以前會改到另一句，畫面沒有提示。每一步現在另外記下它動的是哪幾句；舊版留下的歷史沒有記，能從打的字認出來就認，
認不出來又確定位置變過，就拒絕並保持原樣。
"""
import copy
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import BOTH, content, head, prepared, split, workspace
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects import edit_journal, edit_journal_replay
from twobyteasr.projects.document_read import read_cue_by_id, read_cues
from twobyteasr.projects.studio_project import StudioCue, load_project, save_project
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.timeline import studio_commands as commands
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def fields(key, **values):
    return lambda project: commands.SetCueFieldsCommand(project, key, values, "字幕")


def delete(*keys):
    return lambda project: commands.delete_cues_command(project, set(keys))


def cut(key):
    return lambda project: split(project, key)


def order(project):
    return [cue.id for cue in read_cues(project)]


def outside(project, folder, managed, change, older=False):
    """存檔、在歷史之外改過、再打開。``older``：這份歷史是還沒有記字幕編號的版本寫的。"""
    path = save_project(project, folder / "outside.2byteproj")
    project = load_project(path)
    change(project)
    if older:
        for node in project.studio_state[EDIT_JOURNAL_KEY]["nodes"].values():
            node.pop("captions", None)
    save_project(project, path)
    project = opened(path) if managed else load_project(path)
    return project, workspace(project)[1]


def without(*keys):
    def change(project):
        project.cues = [cue for cue in project.cues if cue.id not in keys]
    return change


def one_more(project):
    """在最前面多一句。"""
    first = project.cues[0]
    project.cues = [StudioCue("new", 0, max(1, first.start_ms), "多出來的一句", first.speaker_id), *project.cues]


def backwards(project):
    """整份字幕換了次序。"""
    project.cues = project.cues[::-1]


def text(project, key):
    return read_cue_by_id(project, key).text


def size(project, key):
    return read_cue_by_id(project, key).appearance_override.get("font_size")


OUTSIDE = pytest.mark.parametrize("change", [without("c1"), without("c1", "c2"), one_more, backwards],
                                  ids=["one gone", "two gone", "one more", "other order"])
SAME = {"text": dict(text="好"), "style": dict(appearance_override={"font_size": 60})}


def seen(project, key):
    return text(project, key), size(project, key)


def made(folder, managed, *edits):
    """做過這些編輯的工程，和每一步的節點與內容。"""
    project, stack = prepared(folder, managed)
    steps = [(head(project), content(project))]
    for edit in edits:
        stack.push(edit(project))
        steps.append((head(project), content(project)))
    return project, stack, steps


# ---- 改回當時那一句 --------------------------------------------------------------

@BOTH
@OUTSIDE
@pytest.mark.parametrize("kind", SAME)
def test_the_caption_that_was_edited_is_the_one_that_changes_back(tmp_path, managed, change, kind):
    project, stack = prepared(tmp_path, managed)
    plain = {key: seen(project, key) for key in ("c4", "c5", "c6", "c7")}
    steps = [head(project)]
    for key in ("c6", "c5"):
        stack.push(fields(key, **SAME[kind])(project))
        steps.append(head(project))
    edited = {key: seen(project, key) for key in plain}
    project, stack = outside(project, tmp_path, managed, change)
    before = order(project)

    assert stack.checkout(steps[1])
    assert {key: seen(project, key) for key in plain} == {**plain, "c6": edited["c6"]}
    assert stack.checkout(steps[0])
    assert {key: seen(project, key) for key in plain} == plain
    stack.undo()
    assert {key: seen(project, key) for key in plain} == {**plain, "c6": edited["c6"]}
    assert stack.checkout(steps[2])
    assert {key: seen(project, key) for key in plain} == edited and order(project) == before


@BOTH
def test_every_step_is_still_reached_after_a_caption_went_missing(tmp_path, managed):
    """中間各種編輯都有。少掉的那一句除外，每一步都要和當時一模一樣。"""
    def shown(project):
        return {cue["id"]: {name: value for name, value in cue.items()} for cue in content(project)["cues"] if cue["id"] != "c1"}
    project, stack = prepared(tmp_path, managed)
    steps = [(head(project), shown(project), order(project))]
    for edit in (fields("c6", text="好"), fields("c5", text="好"), fields("c7", appearance_override={"font_size": 60}),
                 delete("c6"), cut("c8"), fields("c5", text="好的"), delete("c5", "c9"),
                 lambda p: commands.merge_cues_command(p, ["c10", "c11"]), fields("c7", text="嗯")):
        stack.push(edit(project))
        steps.append((head(project), shown(project), order(project)))
    project, stack = outside(project, tmp_path, managed, without("c1"))
    assert order(project) == [key for key in steps[-1][2] if key != "c1"]
    for node, captions, listed in [*reversed(steps[:-1]), *steps[1:], steps[2], steps[-1], steps[0]]:
        assert stack.checkout(node)
        assert shown(project) == captions
        assert order(project) == [key for key in listed if key != "c1"]


@BOTH
def test_several_edits_in_one_step_each_find_their_caption(tmp_path, managed):
    """一步裡先刪掉一句、再改後面兩句：記錄裡的位置是刪掉之後的位置。"""
    project, stack = prepared(tmp_path, managed)
    start, plain = head(project), {key: text(project, key) for key in ("c5", "c6", "c7", "c8")}
    stack.beginMacro("一次做幾件事")
    stack.push(fields("c7", text="好")(project))
    stack.push(delete("c5")(project))
    stack.push(fields("c6", text="好")(project))
    stack.push(fields("c8", text="好")(project))
    stack.endMacro()
    done = head(project)
    project, stack = outside(project, tmp_path, managed, without("c1"))
    listed = order(project)
    assert stack.checkout(start)
    assert {key: text(project, key) for key in plain} == plain
    assert order(project)[3:7] == ["c4", "c5", "c6", "c7"]
    assert stack.checkout(done) and order(project) == listed
    assert [text(project, key) for key in ("c6", "c7", "c8")] == ["好"] * 3


@BOTH
def test_a_change_during_the_session_is_met_the_same_way(tmp_path, managed):
    """不必存檔重開：兔白的「撤回这条」就在同一次開啟裡拿掉一句。"""
    project, stack, steps = made(tmp_path, managed, fields("c6", text="好"), fields("c5", text="好"))
    was = text(prepared(tmp_path, False)[0], "c5")
    project.cues = [cue for cue in project.cues if cue.id != "c1"]
    assert stack.checkout(steps[1][0])
    assert (text(project, "c5"), text(project, "c6")) == (was, "好")


# ---- 刪掉的字幕放回原來的地方 ------------------------------------------------------

@BOTH
@pytest.mark.parametrize("change, around", [
    (without("c1"), ["c4", "c5", "c6"]), (one_more, ["c4", "c5", "c6"]),
    (without("c4"), ["c3", "c5", "c6"]), (without("c6"), ["c4", "c5", "c7"]),
    (without("c4", "c6"), ["c3", "c5", "c7"]), (without("c1", "c4", "c6"), ["c3", "c5", "c7"])],
    ids=["one gone", "one more", "the one before gone", "the one after gone", "both gone", "all three gone"])
def test_a_deleted_caption_comes_back_between_its_neighbours(tmp_path, managed, change, around):
    project, _stack, steps = made(tmp_path, managed, delete("c5"))
    project, stack = outside(project, tmp_path, managed, change)
    without_it = order(project)
    assert stack.checkout(steps[0][0])
    at = order(project).index("c5")
    assert order(project)[at-1:at+2] == around
    assert stack.checkout(steps[1][0]) and order(project) == without_it


@pytest.mark.parametrize("gone", [("c1", "c6"), ("c1", "c4")], ids=["the one after gone", "the one before gone"])
def test_a_caption_that_stood_out_of_order_comes_back_to_its_neighbour(tmp_path, gone):
    """清單不一定照時間排：移到最後面的一句仍站在第六個位置，放回來也要在那裡。"""
    late = 53 * 2400 + 10_000
    project, _stack, steps = made(tmp_path, False, fields("c5", start_ms=late, end_ms=late + 1000), delete("c5"))
    project, stack = outside(project, tmp_path, False, without(*gone))
    assert stack.checkout(steps[1][0])
    assert order(project)[2:5] == [key for key in ("c3", "c4", "c5", "c6", "c7") if key not in gone][:3]


# ---- 找不到或說不準就拒絕，什麼都不改 ------------------------------------------------

def refuses(project, stack, target, match):
    before = head(project), content(project)
    with pytest.raises(ValueError, match=match):
        stack.checkout(target)
    assert (head(project), content(project)) == before


@BOTH
@pytest.mark.parametrize("kind", SAME)
def test_a_caption_that_is_gone_is_not_replaced_by_another(tmp_path, managed, kind):
    """改過的那一句已經不在。下一句內容相同，也不能替它改回去。"""
    project, _stack, steps = made(tmp_path, managed, fields("c6", **SAME[kind]), fields("c5", **SAME[kind]))
    project, stack = outside(project, tmp_path, managed, without("c5"))
    refuses(project, stack, steps[1][0], "已不在工程里")


@BOTH
def test_a_caption_edited_outside_is_still_protected(tmp_path, managed):
    """找到了當時那一句，但它的字在歷史之外改過：照舊不覆蓋。"""
    project, _stack, steps = made(tmp_path, managed, fields("c5", text="好"))
    def change(target):
        target.cues = target.cues[1:]
        next(cue for cue in target.cues if cue.id == "c5").text = "外面改的"
    project, stack = outside(project, tmp_path, managed, change)
    refuses(project, stack, steps[0][0], "已在历史之外改变")


@BOTH
def test_a_change_behind_the_edited_caption_does_not_stop_a_jump(tmp_path, managed):
    project, _stack, steps = made(tmp_path, managed, fields("c5", text="好"), delete("c6"))
    project, stack = outside(project, tmp_path, managed, without("c20"))
    for node, _content in [steps[0], steps[2], steps[1]]:
        assert stack.checkout(node)
    assert text(project, "c5") == "好" and "c6" in order(project)


def row(key):
    return {"id": key, "text": f"{key} 的字"}


def sorted_step():
    """整份字幕換了次序的一步，和它記的字幕。"""
    out = []
    edit_journal.changes({"cues": [row(key) for key in "abc"]}, {"cues": [row(key) for key in "cab"]}, [], out)
    return out, {"c": 0, "a": 1, "b": 2}


def test_a_step_that_sorted_the_captions_can_be_taken_back_and_made_again():
    step, named = sorted_step()
    data = {"cues": [row(key) for key in "cab"]}
    edit_journal_replay.replay_step(data, step, True, named=named)
    assert data == {"cues": [row(key) for key in "abc"]}
    edit_journal_replay.replay_step(data, step, False, named=named)
    assert data == {"cues": [row(key) for key in "cab"]}


@pytest.mark.parametrize("now, reverse", [("abxc", False), ("xcab", True)])
def test_a_step_that_sorted_the_captions_is_refused_when_they_stand_elsewhere(now, reverse):
    """這種步驟說的就是位置，重做到一半時同一個編號會出現兩次，不能用找的。"""
    step, named = sorted_step()
    with pytest.raises(ValueError, match="已在历史之外改变"):
        edit_journal_replay.replay_step({"cues": [row(key) for key in now]}, step, reverse, named=named)


def test_a_place_behind_the_last_caption_is_said_in_words():
    """以前畫面上是一句「list index out of range」。"""
    with pytest.raises(ValueError, match="已在历史之外改变"):
        edit_journal_replay.replay_step({"cues": [row("a")]}, [[["cues", 1, "style_id"], ["x"], ["y"]]], True)


# ---- 舊版留下的歷史 ---------------------------------------------------------------

@BOTH
@OUTSIDE
def test_an_older_history_is_told_by_what_was_typed(tmp_path, managed, change):
    project, stack = prepared(tmp_path, managed)
    plain = {key: text(project, key) for key in ("c4", "c5", "c6", "c7")}
    steps = [head(project)]
    for key in ("c6", "c5"):
        stack.push(fields(key, text="好")(project))
        steps.append(head(project))
    project, stack = outside(project, tmp_path, managed, change, older=True)
    assert stack.checkout(steps[1])
    assert {key: text(project, key) for key in plain} == {**plain, "c6": "好"}
    assert stack.checkout(steps[0])
    assert {key: text(project, key) for key in plain} == plain


@BOTH
@pytest.mark.parametrize("back", [True, False], ids=["back", "forward"])
def test_an_older_step_that_names_nobody_is_refused_once_the_places_have_shifted(tmp_path, managed, back):
    """樣式的舊記錄說不出是哪一句。同一趟裡已經看到別句換了位置，就不猜。"""
    same = SAME["style"]
    edits = [fields("c6", **same), fields("c5", **same), fields("c9", text="嗯")]
    project, stack, steps = made(tmp_path, managed, *edits)
    if not back:
        assert stack.checkout(steps[0][0])
    project, stack = outside(project, tmp_path, managed, without("c1"), older=True)
    refuses(project, stack, steps[1][0] if back else steps[3][0], "已在历史之外改变")


@BOTH
def test_an_older_history_of_an_untouched_project_goes_everywhere(tmp_path, managed):
    project, _stack, steps = made(tmp_path, managed, fields("c6", text="好"), fields("c5", **SAME["style"]), delete("c4"),
                                  cut("c8"), fields("c5", text="好"))
    project, stack = outside(project, tmp_path, managed, lambda _project: None, older=True)
    for node, was in [*reversed(steps[:-1]), *steps[1:], steps[0]]:
        assert stack.checkout(node) and content(project) == was


def test_two_captions_given_the_same_text_at_once_are_not_told_apart():
    """舊記錄裡一次把兩句改成同樣的字：分不出誰是誰，就照原來的位置核對。"""
    step = [[["cues", 0, "text"], ["甲"], ["好"]], [["cues", 1, "text"], ["乙"], ["好"]],
            [["studio_state", "manual_caption_text"], [], [{"b": "好", "a": "好"}]]]
    data = {"cues": [{"id": "a", "text": "好"}, {"id": "b", "text": "好"}], "studio_state": {"manual_caption_text": {"a": "好", "b": "好"}}}
    edit_journal_replay.replay_step(data, step, True)
    assert data == {"cues": [{"id": "a", "text": "甲"}, {"id": "b", "text": "乙"}], "studio_state": {}}


# ---- 記下來的是什麼 ---------------------------------------------------------------

@BOTH
def test_a_step_names_its_captions_and_their_records_stay_as_they_were(tmp_path, managed):
    """位置是這一步做完以後的位置。放進或拿掉字幕的那一步，記的是兩邊的鄰居。"""
    project, stack = prepared(tmp_path, managed)
    def last():
        graph = history.journal(project)
        return graph["nodes"][graph["head"]]
    stack.push(fields("c5", text="好")(project))
    assert last()["captions"] == {"c5": 5}
    before = history._capture(project)
    stack.push(delete("c4", "c9")(project))
    assert last()["captions"] == {"c3": 3, "c5": 4, "c8": 7, "c10": 8}
    assert sorted(record[3] for record in last()["delta"] if record[0] == ["cues"]) == [4, 9]
    assert {tuple(record[0][:1]) for record in history._diff(before, history._capture(project))} >= {("cues",)}


def test_the_names_follow_what_is_put_in_and_taken_out():
    class Row:
        def __init__(self, key):
            self.id = key
    rows = [Row(key) for key in "abXYdf"]
    records = [[["cues"], [{"id": "e"}], [], 4], [["cues"], [{"id": "c"}], [], 2], [["cues", 2, "text"], [""], ["x"]],
               [["cues"], [], [{"id": "X"}, {"id": "Y"}], 2], [["effects", "a"], [1], [2]]]
    # e 拿掉（在 d、f 之間），c 拿掉（在 b、d 之間），改了 d，再放進 X、Y
    assert edit_journal.named_captions(records, rows) == {"b": 1, "d": 4, "f": 5}


@BOTH
def test_a_step_with_many_captions_is_followed_too(tmp_path, managed):
    """超過 256 筆記錄的步驟在記憶體裡是另一種形式。"""
    project, stack = prepared(tmp_path, managed)
    start, plain = head(project), {cue.id: cue.text for cue in read_cues(project)}
    stack.beginMacro("全部改掉")
    for key in plain:
        stack.push(fields(key, text="好", appearance_override={"font_size": 60})(project))
    stack.endMacro()
    node = history.journal(project)["nodes"][head(project)]
    assert len(node["delta"]) >= edit_journal.PACK_FROM and len(node["captions"]) == len(plain)
    project, stack = outside(project, tmp_path, managed, without("c1"))
    refuses(project, stack, start, "已不在工程里")          # 少掉的那一句也在這一步裡

    project, stack, _steps = made(tmp_path, managed)
    start = head(project)
    stack.beginMacro("除了第二句")
    for key in plain.keys() - {"c1"}:
        stack.push(fields(key, text="好", appearance_override={"font_size": 60})(project))
    stack.endMacro()
    project, stack = outside(project, tmp_path, managed, without("c1"))
    assert stack.checkout(start)
    assert {cue.id: cue.text for cue in read_cues(project)} == {key: value for key, value in plain.items() if key != "c1"}


@BOTH
def test_a_ripple_in_the_same_step_keeps_the_names_right(tmp_path, managed):
    """波紋刪除的記錄要等到有人看才寫出來；同一步裡改過的字幕仍然找得到。"""
    project, stack = prepared(tmp_path, managed)
    start, was = head(project), content(project)
    stack.beginMacro("改字再剪")
    stack.push(fields("c40", text="好")(project))
    stack.push(ripple_ranges_command(project, [(60000, 65000)]))
    stack.push(fields("c41", text="好")(project))
    stack.endMacro()
    done, after = head(project), content(project)
    named, listed = history.journal(project)["nodes"][done]["captions"], order(project)
    assert {listed[place]: place for place in named.values()} == named and {"c40", "c41"} <= named.keys()
    project, stack = outside(project, tmp_path, managed, lambda _project: None)
    assert stack.checkout(start) and content(project) == was
    assert stack.checkout(done) and content(project) == after


@BOTH
def test_the_names_are_kept_in_the_saved_project_and_through_a_star(tmp_path, managed):
    project, stack, steps = made(tmp_path, managed, fields("c5", text="好"))
    stack.star(steps[1][0])
    stack.push(fields("c6", text="好")(project))
    saved = load_project(save_project(project, tmp_path / "again.2byteproj")).studio_state[EDIT_JOURNAL_KEY]
    assert [saved["nodes"][key]["captions"] for key in (steps[1][0], saved["head"])] == [{"c5": 5}, {"c6": 6}]
    assert copy.deepcopy(saved)["nodes"][steps[1][0]]["star"]
