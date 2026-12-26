"""編輯歷史可以跳回任何一步，包括復原後改走別條路而留下的分支，存檔重開後也一樣。

歷史只記「改了什麼」。每一步的完整內容另外抄下來，跳到哪一步就要和當時抄的一模一樣。
"""
import copy
import os
import random

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QWidget

from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects import edit_journal
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY, StudioRevisionStore
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.timeline import studio_commands as commands
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, ripple_ranges_command


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def recording(overlaps=False):
    """兩位說話人輪流講；預設彼此不重疊。重疊的字幕會由產品自動提早一點收尾。"""
    project = recognised(13, 54)
    if not overlaps:
        for cue, following in zip(project.cues, project.cues[1:]):
            cue.end_ms = min(cue.end_ms, following.start_ms - 40)
            cue.transform.pop("display_handoff", None)
        project.validate()
    return project


def workspace(project):
    page = QWidget()
    page.project = project
    page._revision_store = StudioRevisionStore(project)
    state_for(project).subscribe(page._revision_store.consume)
    return page, history.HistoryStack(page)


def content(project):
    """使用者看得到的全部內容；時間戳、畫面代數與可由字幕重算的檢查結果不算。"""
    owner = vars(project).get("_formal_owner")
    managed = owner is not None and owner.snapshot is not None and not owner.legacy
    payload = copy.deepcopy(owner.pin(project).to_payload() if managed else project.to_dict())
    payload["studio_state"].pop(EDIT_JOURNAL_KEY, None)
    for name in ("updated_at", "created_at"):
        payload.pop(name)
    payload["generation_metadata"].pop("display_overlap_audit", None)
    (payload["generation_metadata"].get("translation_records") or {}).pop("history", None)
    for receipt in payload["studio_state"].get("caption_timeline", {}).get("instances", {}).values():
        receipt.pop("display_interval", None)
        if not receipt.get("word_clock_offset_ms"):
            receipt.pop("word_clock_offset_ms", None)
    for cue in payload["cues"]:
        cue.pop("appearance_generation", None)
    return payload


def middle(project, key):
    cue = read_cue_by_id(project, key)
    return cue, (cue.start_ms + cue.end_ms) // 2


def split(project, key):
    cue, at = middle(project, key)
    return commands.split_cue_command(project, key, at, cue.text[:6], cue.text[6:])


def cut_clip(project, at):
    track = project.video_tracks[0]
    clip = next(c for c in track.clips if c.timeline_in_ms < at < c.timeline_out_ms)
    return clip_edit_command(project, track.id, "split", clip_id=clip.id, time_ms=at)


def together(stack, project):
    stack.beginMacro("一次做兩件事")
    stack.push(commands.SetCueFieldsCommand(project, "c30", {"text": "一起改的第一句"}, "字幕"))
    stack.push(commands.delete_cues_command(project, {"c33"}))
    stack.endMacro()


STEPS = {
    "text": lambda s, p: s.push(commands.SetCueFieldsCommand(p, "c3", {"text": "改過的文字"}, "字幕")),
    "time": lambda s, p: s.push(commands.SetCueFieldsCommand(p, "c4", {"end_ms": read_cue_by_id(p, "c4").end_ms - 300}, "時間")),
    "split": lambda s, p: s.push(split(p, "c10")),
    "translation": lambda s, p: s.push(commands.SetCueTranslationCommand(p, "c12", "a better line")),
    "delete": lambda s, p: s.push(commands.delete_cues_command(p, {"c20", "c22"})),
    "merge": lambda s, p: s.push(commands.merge_cues_command(p, ["c24", "c27"])),
    "two at once": lambda s, p: together(s, p),
    "cut": lambda s, p: s.push(cut_clip(p, 40000)),
    "ripple": lambda s, p: s.push(ripple_ranges_command(p, [(60000, 65000)])),
    "text again": lambda s, p: s.push(commands.SetCueFieldsCommand(p, "c3", {"text": "再改一次"}, "字幕")),
}


def head(project):
    return history.journal(project)["head"]


def prepared(folder, managed, overlaps=False):
    project = recording(overlaps)
    if managed:
        project = opened(save_project(project, folder / "work.2byteproj"))
    return project, workspace(project)[1]


BOTH = pytest.mark.parametrize("managed", [True, False], ids=["opened from a file", "never saved"])


@BOTH
@pytest.mark.parametrize("seed", range(2))
def test_every_step_can_be_reached_from_every_other(tmp_path, seed, managed):
    pick = random.Random(seed)
    project, stack = prepared(tmp_path, managed)
    seen, order = {head(project): content(project)}, [head(project)]
    names = list(STEPS)
    pick.shuffle(names)
    for number, name in enumerate(names):
        STEPS[name](stack, project)
        assert head(project) not in seen, name
        seen[head(project)] = content(project)
        order.append(head(project))
        if number in (4, 7):  # 回到兩步之前改做別的：原本那兩步成為另一條分支
            assert stack.checkout(order[-3]) and content(project) == seen[order[-3]]
            stack.push(commands.SetCueFieldsCommand(project, "c50", {"text": f"另一條路 {number}"}, "字幕"))
            seen[head(project)] = content(project)
            assert stack.checkout(order[-1]) and content(project) == seen[order[-1]]
    assert len(seen) == len(STEPS) + 3
    route = [*seen] * 2
    pick.shuffle(route)
    for node in route:
        if node != head(project):
            assert stack.checkout(node)
        assert head(project) == node and content(project) == seen[node]
    stack.undo()
    assert content(project) == seen[head(project)]
    stack.redo()
    assert content(project) == seen[head(project)] and head(project) == route[-1]


def there_and_back(project, stack, name, *, first_undo):
    """做一步，（復原再重做），從歷史跳回去，再跳回來。"""
    start, before = head(project), content(project)
    STEPS[name](stack, project)
    end, after = head(project), content(project)
    if first_undo:
        stack.undo()
        assert head(project) == start and content(project) == before
        stack.redo()
        assert head(project) == end and content(project) == after
    assert stack.checkout(start) and content(project) == before
    assert stack.checkout(end) and content(project) == after


REFUSED = pytest.mark.xfail(strict=True, raises=ValueError, reason=(
    "產品缺陷：改字幕文字後只要復原再重做一次，歷史就說「已在歷史之外改變」而拒絕跳轉"))


@BOTH
@pytest.mark.parametrize("name", [pytest.param(name, marks=REFUSED) if name in ("text", "text again", "two at once") else name for name in STEPS])
def test_undo_and_redo_do_not_lock_the_history(tmp_path, name, managed):
    there_and_back(*prepared(tmp_path, managed), name, first_undo=True)


SHIFTED = pytest.mark.xfail(strict=True, reason=(
    "產品缺陷：有自動錯開的重疊字幕時，跳到歷史某一步會改動其他字幕的結束時間，之後再跳可能被拒絕"))


@BOTH
@pytest.mark.parametrize("name", list(STEPS))
def test_other_captions_keep_their_times_when_history_moves(tmp_path, name, managed, request):
    if not managed and name != "cut":
        request.applymarker(SHIFTED)
    there_and_back(*prepared(tmp_path, managed, overlaps=True), name, first_undo=False)


LOCKED = pytest.mark.xfail(strict=True, reason=(
    "產品缺陷：切開或合併有譯文的字幕、存檔再打開後，產品自動補上譯文的上下文識別，歷史就拒絕跳過那一步"))


@BOTH
@pytest.mark.parametrize("name", list(STEPS))
def test_the_history_still_works_after_reopening(tmp_path, name, managed, request):
    if managed and name in ("split", "merge"):
        request.applymarker(LOCKED)
    project, stack = prepared(tmp_path, managed)
    start, before = head(project), content(project)
    STEPS[name](stack, project)
    end, after = head(project), content(project)
    path = save_project(project, tmp_path / "saved.2byteproj")
    again = opened(path) if managed else load_project(path)
    _page, stack = workspace(again)
    assert head(again) == end and content(again) == after
    assert stack.checkout(start) and content(again) == before
    assert stack.checkout(end) and content(again) == after


def test_a_changed_document_is_not_overwritten_by_old_history(tmp_path):
    """歷史以外改過同一處：寧可停下來說明，也不能把別的內容蓋掉。"""
    project, stack = prepared(tmp_path, False)
    start = head(project)
    STEPS["text"](stack, project)
    STEPS["split"](stack, project)
    project.cues[3].text = "從別處改的"
    kept = content(project)
    with pytest.raises(ValueError):
        stack.checkout(start)
    assert content(project) == kept


# ---- 記錄本身：任何兩份內容之間 -------------------------------------------------

def value(pick, depth=0):
    kind = pick.randrange(7 if depth < 3 else 4)
    if kind < 4:
        return pick.choice((None, True, 0, 1, "a", "b", "", 2.5))
    if kind < 6:
        return [value(pick, depth + 1) for _ in range(pick.randrange(5))]
    return {pick.choice("abcd"): value(pick, depth + 1) for _ in range(pick.randrange(4))}


def variation(pick, old):
    """改幾處的版本：真實的編輯大多只動一小部分，而且清單裡常有一樣的項目。"""
    if isinstance(old, dict) and old and pick.random() < .8:
        new = {key: variation(pick, part) if pick.random() < .5 else part for key, part in old.items() if pick.random() < .9}
        return {**new, "e": 1} if pick.random() < .3 else new
    if isinstance(old, list) and pick.random() < .8:
        new, at = list(old), pick.randrange(len(old) + 1)
        new[at:at + pick.randrange(3)] = [value(pick, 2) for _ in range(pick.randrange(3))]
        return new
    return value(pick, 2)


@pytest.mark.parametrize("seed", range(20))
def test_the_record_of_a_change_leads_both_ways(seed):
    pick = random.Random(seed)
    for _ in range(60):
        old = {name: value(pick) for name in ("effects", "render_settings", "style_recipes")}
        new = {name: variation(pick, part) for name, part in old.items()}
        records = []
        edit_journal.changes(old, new, [], records)
        assert bool(records) is (old != new)
        there = copy.deepcopy(old)
        for record in records:
            history._replay(there, record, False)
        back = copy.deepcopy(new)
        for record in reversed(records):
            history._replay(back, record, True)
        assert there == new and back == old


def test_a_changed_list_is_recorded_without_its_unchanged_ends():
    records = []
    edit_journal.changes([1, 2, 2, 3, 4], [1, 2, 3, 4], ["cues"], records)
    assert records == [[["cues"], [2], [], 2]]
    records.clear()
    edit_journal.changes(["a", "b", "c"], ["a", "x", "y", "c"], ["cues"], records)
    assert records == [[["cues"], ["b"], ["x", "y"], 1]]


@pytest.mark.parametrize("left", [0, 3, 300])
@pytest.mark.parametrize("right", [0, 3, 300])
@pytest.mark.parametrize("packed", [(False, False), (True, False), (False, True), (True, True)])
def test_two_steps_become_one_without_losing_a_record(left, right, packed):
    first = [[["cues", n], [n], [n + 1]] for n in range(left)]
    second = [[["effects", str(n)], [], ["新"]] for n in range(right)]
    parts = [edit_journal.JournalRecords.of(copy.deepcopy(rows)) if hold else copy.deepcopy(rows) for rows, hold in zip((first, second), packed)]
    whole = edit_journal.joined(*parts)
    assert list(whole) == first + second and len(whole) == left + right and bool(whole) is bool(left + right)
    assert list(whole[:2]) == (first + second)[:2]
