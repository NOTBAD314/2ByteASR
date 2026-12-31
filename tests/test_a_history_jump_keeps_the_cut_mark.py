"""被剪穿過的字幕有一個標記：它的聲音來自剪口兩邊，逐字時間不能套同一個時鐘。跳回歷史時，標記要和當時一樣。

標記不一定是「剪穿」那一步寫下的：和剪過的一句合併也會寫。以前往回跳時只看字幕本身還有沒有剪過的跡象，沒有就拿掉標記，
於是剪過、合併、再剪之後，往回一步標記就不見了，再往前每一步都說「字段已在历史之外改变」。
現在該不該有標記，由更早的步驟來說；更早的步驟都沒提，才是舊版剪的（舊版不寫標記）。
"""
import copy
import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import BOTH, content, head, prepared, split, workspace
from tests.test_managed_recognition_project_20261207 import opened, recognised
from tests.test_history_tells_edits_from_upkeep import rewritten, unmarked
from twobyteasr.projects import edit_journal
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.edit_journal import JournalRecords, changes, last_written
from twobyteasr.projects.edit_journal_replay import CUT_MARK, RECEIPTS, replay_step
from twobyteasr.projects.studio_project import save_project
from twobyteasr.studio.history_drawer_ui import journal
from twobyteasr.timeline import studio_commands as commands
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


# ---- 步驟 -----------------------------------------------------------------------
# c6 和 c7 是同一位說話人相鄰的兩句，中間隔 40 毫秒。

def cut(key, first, last):
    """剪掉這一句裡的一段；``last`` 是負數時從句尾算。"""
    def edit(project):
        cue = read_cue_by_id(project, key)
        return ripple_ranges_command(project, [(cue.start_ms + first, (cue.end_ms if last <= 0 else cue.start_ms) + last)])
    return edit


def through(project):
    """從句中一直剪到這一句後面。"""
    cue = read_cue_by_id(project, "c7")
    return ripple_ranges_command(project, [(cue.start_ms + 150, cue.end_ms + 600)])


def pause(project):
    """兩句之間的停頓剪短：後一句從此走另一個時鐘。"""
    end, start = read_cue_by_id(project, "c6").end_ms, read_cue_by_id(project, "c7").start_ms
    return ripple_ranges_command(project, [(end + 5, start - 5)])


def join(project):
    return commands.merge_cues_command(project, ["c6", "c7"])


def write(key, text):
    return lambda project: commands.SetCueFieldsCommand(project, key, {"text": text}, "字幕")


most = cut("c6", 100, -100)
WAYS = {
    "joined to a cut one": (through, join, most),
    "joined, then something else": (through, join, write("c20", "別的一句"), most, write("c21", "再一句")),
    "joined across two clocks": (pause, join, most),
    "joined, cut and cut again": (through, join, most, cut("c6", 20, 60)),
    "joined and split": (through, join, lambda project: split(project, "c6"), most),
}
every_way = pytest.mark.parametrize("name", WAYS)


def receipts(project):
    return content(project)["studio_state"]["caption_timeline"]["instances"]


def edited(folder, managed, steps):
    """做完這些步驟的工程，和每一步當時的內容。"""
    project, stack = prepared(folder, managed)
    seen = {head(project): content(project)}
    for step in steps:
        stack.push(step(project))
        seen[head(project)] = content(project)
    return project, stack, seen


def reaches_every_step(project, stack, seen, route=None):
    first, *_others, last = seen
    for node in route or [*reversed(seen), *seen, first, last, *list(seen)[1::2], first, *list(seen)[::-2]]:
        assert head(project) == node or stack.checkout(node)
        assert content(project) == seen[node]


# ---- 每一步都跳得到，標記和當時一樣 --------------------------------------------------

@BOTH
@every_way
def test_every_step_is_reached_with_the_mark_it_had(tmp_path, name, managed):
    project, stack, seen = edited(tmp_path, managed, WAYS[name])
    marks = [step["studio_state"]["caption_timeline"]["instances"]["c6"].get(CUT_MARK) for step in list(seen.values())[1:]]
    assert marks[-1] is True and None in marks or name.startswith("joined across") and marks[-1] is True
    reaches_every_step(project, stack, seen)


@every_way
def test_the_same_after_saving_and_opening(tmp_path, name):
    project, _stack, seen = edited(tmp_path, True, WAYS[name])
    project = opened(save_project(project, tmp_path / "again.2byteproj"))
    reaches_every_step(project, workspace(project)[1], seen)


def test_undo_and_jumps_can_take_turns(tmp_path):
    project, stack, seen = edited(tmp_path, True, WAYS["joined to a cut one"])
    start, _cut, joined, end = seen
    stack.undo()
    assert head(project) == joined and content(project) == seen[joined]
    stack.redo()
    reaches_every_step(project, stack, seen, [joined, start])
    for node, turn in ((joined, stack.undo), (end, stack.undo), (joined, stack.redo), (start, stack.redo)):
        turn()      # 跳轉本身也能復原
        assert head(project) == node and content(project) == seen[node]


def test_another_branch_from_the_joined_caption(tmp_path):
    """從剪掉大半的那一條，跳到合併以後改走的另一條。"""
    project, stack, seen = edited(tmp_path, True, WAYS["joined to a cut one"])
    start, _cut, joined, end = seen
    stack.checkout(joined)
    stack.push(write("c6", "合併以後改的字")(project))
    seen[head(project)] = content(project)
    reaches_every_step(project, stack, seen, [end, head(project), end, start, end, joined, head(project)])


@BOTH
def test_joined_and_cut_in_one_step(tmp_path, managed):
    project, stack, seen = edited(tmp_path, managed, [through])
    stack.beginMacro("一次做兩件事")
    stack.push(join(project))
    stack.push(most(project))
    stack.endMacro()
    seen[head(project)] = content(project)
    reaches_every_step(project, stack, seen)


# ---- 標記已經不見的工程 --------------------------------------------------------------

def lost(project, folder, key="c6", **more):
    """之前的版本往回跳，把標記弄丟以後存下的檔案。"""
    path = save_project(project, folder / "lost.2byteproj")
    saved = json.loads(path.read_text(encoding="utf-8"))
    receipt = saved["studio_state"]["caption_timeline"]["instances"][key]
    del receipt[CUT_MARK]
    receipt.update(more)
    path.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
    project = opened(path)
    assert CUT_MARK not in receipts(project)[key]
    return project, workspace(project)[1]


@every_way
def test_a_project_that_lost_the_mark_is_not_locked(tmp_path, name):
    """弄丟標記不是使用者改的。每一步仍然到得了，經過寫下標記的那一步以後，標記也回來。"""
    project, stack, seen = edited(tmp_path, True, WAYS[name])
    joined = next(node for node, step in seen.items() if step["studio_state"].get("caption_timeline", {}).get(
        "instances", {}).get("c6", {}).get(CUT_MARK))
    for node in list(seen)[list(seen).index(joined):]:
        stack.checkout(node)
        hurt, again = lost(project, tmp_path)
        reaches_every_step(hurt, again, seen, [next(iter(seen)), *seen, *reversed(seen)])


def test_going_back_over_the_cut_brings_a_lost_mark_back(tmp_path):
    project, _stack, seen = edited(tmp_path, True, WAYS["joined to a cut one"])
    hurt, stack = lost(project, tmp_path)
    reaches_every_step(hurt, stack, seen, [list(seen)[2]])


@pytest.mark.parametrize("more", [{"needs_review": "別的提示"}, {"text": "別的字"}], ids=["note", "text"])
def test_a_caption_changed_elsewhere_is_still_not_overwritten(tmp_path, more):
    """只有標記不同才放行；同一句還有別的地方不同，照舊擋下，什麼都不改。"""
    project, _stack, seen = edited(tmp_path, True, WAYS["joined to a cut one"])
    hurt, stack = lost(project, tmp_path, **more)
    kept = content(hurt)
    with pytest.raises(ValueError):
        stack.checkout(next(iter(seen)))
    assert content(hurt) == kept


# ---- 舊版剪的：更早的步驟都沒有寫過標記 -----------------------------------------------------

NOTE = "ripple_boundary_requires_manual_text_review:no_complete_surviving_token"


def step(before, after):
    """一步的記錄，和做完以後的內容。"""
    whole = [{RECEIPTS[0]: {RECEIPTS[1]: {RECEIPTS[2]: {"a": {"text": "字", "words": [], **side}}}}} for side in (before, after)]
    records = []
    changes(*whole, [], records)
    return records, whole[1]


@pytest.mark.parametrize("earlier, mark", [(None, False), (lambda path: None, False), (lambda path: [], False), (lambda path: [True], True)],
                         ids=["not asked", "no step tells", "taken away", "written"])
@pytest.mark.parametrize("now", [{CUT_MARK: True}, {}], ids=["marked", "not marked"])
def test_the_earlier_steps_say_whether_the_mark_stays(now, earlier, mark):
    records, data = step({}, {"needs_review": NOTE})
    held = data[RECEIPTS[0]][RECEIPTS[1]][RECEIPTS[2]]["a"]
    held.update(now)
    replay_step(data, records, True, earlier=earlier)
    assert (CUT_MARK in held) is mark and "needs_review" not in held


@pytest.mark.parametrize("before, after", [
    ({"needs_review": NOTE}, {"needs_review": NOTE, "word_alignment": "no_complete_surviving_token"}),
    ({"source_cue_id": "一"}, {"source_cue_id": "二"})], ids=["cut again", "not about a cut"])
def test_a_step_that_did_not_cut_first_leaves_the_mark_alone(before, after):
    records, data = step(before, after)
    held = data[RECEIPTS[0]][RECEIPTS[1]][RECEIPTS[2]]["a"]
    held[CUT_MARK] = True
    replay_step(data, records, True, earlier=lambda path: pytest.fail("不必問"))
    assert held[CUT_MARK] is True


def test_going_forward_leaves_the_mark_to_the_step():
    """再剪一次，剪口落在兩個字之間，跡象就沒有了；標記還在，往前走時不必問。"""
    records, after = step({"needs_review": NOTE}, {})
    data = step({}, {"needs_review": NOTE})[1]
    for side in (after, data):
        side[RECEIPTS[0]][RECEIPTS[1]][RECEIPTS[2]]["a"][CUT_MARK] = True
    replay_step(data, records, False, earlier=lambda path: pytest.fail("不必問"))
    assert data == after


def test_a_later_step_does_not_speak_for_an_older_versions_cut(tmp_path):
    """舊版剪過（沒寫標記），這一版再剪一次才寫。一次跳回最初：那時還沒剪，不能留著後來的標記。"""
    project, _stack, seen = edited(tmp_path, True, [cut("c7", 100, -100)])
    path = save_project(project, tmp_path / "older.2byteproj")
    project = opened(rewritten(path, lambda saved: saved.update(studio_state=unmarked(saved["studio_state"]))))
    stack = workspace(project)[1]
    assert CUT_MARK not in receipts(project)["c7"]
    stack.push(cut("c7", 20, 60)(project))
    assert receipts(project)["c7"][CUT_MARK] is True
    stack.push(write("c20", "別的一句")(project))
    assert stack.checkout(next(iter(seen)))
    assert content(project) == next(iter(seen.values()))


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("held", [True, False])
def test_the_step_that_wrote_the_mark_does_not_mind_whether_it_is_there(held, reverse):
    records, after = step({}, {CUT_MARK: True, "needs_review": NOTE})
    before = step({}, {})[1]
    data = copy.deepcopy(after if reverse else before)
    receipt = data[RECEIPTS[0]][RECEIPTS[1]][RECEIPTS[2]]["a"]
    receipt.pop(CUT_MARK, None)
    if held:
        receipt[CUT_MARK] = True
    replay_step(data, records, reverse, earlier=lambda path: pytest.fail("這一步自己說了"))
    assert data == (before if reverse else after)


# ---- 更早的步驟說了什麼 ------------------------------------------------------------------

PATH = [*RECEIPTS, "a", CUT_MARK]
WROTE = [[PATH, [], [True]]]
TOOK = [[PATH, [True], []]]
OTHER = [[["cues", 3, "text"], ["一"], ["二"]], [[*RECEIPTS, "b", CUT_MARK], [], [True]], [[*RECEIPTS, "a", "text"], ["一"], ["二"]]]


@pytest.mark.parametrize("pack", [list, JournalRecords.of, lambda records: JournalRecords(edit_journal._pack(records, 1))],
                         ids=["plain", "packed", "compressed"])
@pytest.mark.parametrize("steps, said", [
    ([], None), ([OTHER], None), ([WROTE], [True]), ([OTHER, WROTE], [True]), ([TOOK, WROTE], []), ([WROTE, TOOK], [True]),
    ([[*WROTE, *TOOK]], []), ([[*TOOK, *WROTE]], [True]), ([[*WROTE, *OTHER]], [True]),
    ([[[PATH[:4], [], [{CUT_MARK: True}]]]], [True]), ([[[PATH[:4], [{CUT_MARK: True}], [{"text": "一"}]]]], []),
    ([[[PATH[:4], [{CUT_MARK: True}], []]]], []), ([[[PATH[:2], [], [{"instances": {"a": {CUT_MARK: True}, "b": {}}}]]]], [True]),
    ([[[PATH[:2], [], [{"instances": {"b": {CUT_MARK: True}}}]]]], [])])
def test_the_newest_step_that_names_the_mark_counts(steps, said, pack):
    assert last_written([pack(step) for step in steps], PATH) == said


@pytest.mark.parametrize("parts, said", [((WROTE, TOOK), []), ((TOOK, WROTE), [True]), ((WROTE, OTHER), [True])])
def test_the_last_part_of_a_step_counts(parts, said):
    assert last_written([JournalRecords(*map(edit_journal._pack, parts))], PATH) == said


def test_a_step_that_never_writes_a_mark_is_not_unpacked(monkeypatch):
    monkeypatch.setattr(edit_journal.marshal, "loads", lambda _data: pytest.fail("不必拆開"))
    assert last_written([JournalRecords.of(OTHER[::2]), JournalRecords(edit_journal._pack(OTHER[::2], 1))], PATH) is None


def test_a_long_project_tells_without_writing_its_ripples_out(tmp_path, monkeypatch):
    """長工程剪掉一段時，後面每一句都要移動，那一步先不展開。問標記時也不必為此展開。"""
    long = recognised(5, 150)
    for cue, following in zip(long.cues, long.cues[1:]):
        cue.end_ms = min(cue.end_ms, following.start_ms - 40)
        cue.transform.pop("display_handoff", None)
    project, seen = opened(save_project(long, tmp_path / "long.2byteproj")), []
    first = next(cue for cue, following in zip(project.cues[4:], project.cues[5:]) if cue.speaker_id == following.speaker_id)
    first, second = first.id, project.cues[project.cues.index(first) + 1].id
    stack = workspace(project)[1]
    for step in (cut(second, 150, 600), lambda known: commands.merge_cues_command(known, [first, second])):
        stack.push(step(project))
    project = opened(save_project(project, tmp_path / "long.2byteproj"))
    stack = workspace(project)[1]
    for step in (cut("c1", 100, -100), cut(first, 100, -100)):
        stack.push(step(project))
        seen.append(head(project))
    pause, end = seen
    nodes = journal(project)["nodes"]
    assert nodes[pause]["delta"].deferred and nodes[end]["delta"].deferred
    with monkeypatch.context() as patch:
        patch.setattr(edit_journal.CaptionChange, "records", lambda _self: pytest.fail("不必展開"))
        for key, said in ((first, [True]), ("c1", [True]), ("c2", []), ("gone", [])):
            assert last_written([nodes[pause]["delta"], WROTE], [*RECEIPTS, key, CUT_MARK]) == said
    assert stack.checkout(pause) and receipts(project)[first][CUT_MARK] is True
    assert stack.checkout("root")
