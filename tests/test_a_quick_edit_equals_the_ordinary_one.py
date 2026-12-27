"""大工程的快速路徑（只換被改到的幾句）和一般路徑必須得到完全一樣的字幕、字詞時間、復原結果與編輯歷史。"""
import json
import os
import random
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import content, head, workspace
from tests.test_managed_recognition_project_20261207 import document, opened, recognised
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.studio_project import StudioCue, save_project
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.timeline import studio_commands as commands
from twobyteasr.timeline.managed_caption_splice import ManagedIntervals, ManagedSplice, prepare_intervals
from twobyteasr.timeline.studio_commands import EditCueIntervalsCommand


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def pair(tmp_path):
    """同一份工程各開一次：一份可走快速路徑，一份只走一般路徑。每句之間留有空檔。"""
    project = recognised(5, 90)                      # 少於 64 句時產品不用快速路徑
    for cue, following in zip(project.cues, project.cues[1:]):
        cue.end_ms = min(cue.end_ms, following.start_ms - 500)
        cue.transform.pop("display_handoff", None)
    for name in ("translations", "translation_records"):
        project.generation_metadata.pop(name)
    project.validate()
    path = save_project(project, tmp_path / "work.2byteproj")
    return opened(path), opened(path, managed=False)


def differences(left, right, path=""):
    """兩份內容不同的地方；整份直接比會讓失敗訊息算上好幾分鐘。"""
    if isinstance(left, dict) and isinstance(right, dict):
        return [row for key in sorted({*left, *right}, key=str) for row in differences(left.get(key), right.get(key), f"{path}/{key}")]
    if isinstance(left, list) and isinstance(right, list) and len(left) == len(right):
        return [row for n, (a, b) in enumerate(zip(left, right)) for row in differences(a, b, f"{path}/{n}")]
    return [] if left == right else [(path, str(left)[:200], str(right)[:200])]


def written(project):
    """整份字幕內容；「顯示區間」與「字詞時鐘偏移 0」沒寫就是照字幕本身，寫了就必須一致。"""
    value = json.loads(document(project))
    times = {cue["id"]: [cue["start_ms"], cue["end_ms"]] for cue in value["cues"]}
    for key, receipt in value["state"]["caption_timeline"]["instances"].items():
        receipt.setdefault("display_interval", times.get(key))
        receipt.setdefault("word_clock_offset_ms", 0)
    return value


def same(*projects):
    first, *others = [written(project) for project in projects]
    for other in others:
        assert not differences(first, other)
    return first


def dragged(project, key, start, end, speaker=None):
    """拖動一句：工作室先問快速路徑，不行才走一般的。"""
    cue = read_cue_by_id(project, key)
    speaker = speaker or cue.speaker_id
    quick = prepare_intervals(project, {key: (start, end, speaker)}, "調整")
    return quick if quick is not None else EditCueIntervalsCommand(project, {key: SimpleNamespace(start_ms=start, end_ms=end, speaker_id=speaker)})


def make(project, kind, key, amount):
    cue = read_cue_by_id(project, key)
    if kind == "move":
        return dragged(project, key, cue.start_ms + amount, cue.end_ms + amount)
    if kind == "head":
        return dragged(project, key, cue.start_ms + amount, cue.end_ms)
    if kind == "tail":
        return dragged(project, key, cue.start_ms, cue.end_ms + amount)
    if kind == "track":
        return dragged(project, key, cue.start_ms, cue.end_ms, "S00" if cue.speaker_id == "S01" else "S01")
    if kind == "add":
        return commands.add_cue_command(project, StudioCue(f"new-{key}", cue.end_ms + 60, cue.end_ms + 300, "補上的一句", cue.speaker_id))
    if kind == "delete":
        return commands.delete_cues_command(project, (key,))
    following = f"c{int(key[1:]) + 1}"
    return commands.merge_cues_command(project, (key, following))


KINDS = ("move", "head", "tail", "track", "add", "delete", "merge")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("amount", [-120, 1, 90])
def test_one_edit_is_the_same_both_ways(pair, kind, amount):
    quick, plain = pair
    start = same(quick, plain)
    first, second = make(quick, kind, "c12", amount), make(plain, kind, "c12", amount)
    assert isinstance(first, ManagedIntervals if kind in KINDS[:4] else ManagedSplice) and not isinstance(second, ManagedSplice)
    for command in (first, second):
        command.redo()
    assert differences(same(quick, plain), start)
    for command in (first, second):
        command.undo()
    assert not differences(same(quick, plain), start)
    for command in (first, second):
        command.redo()
    same(quick, plain)


@pytest.mark.parametrize("seed", range(4))
def test_a_long_session_is_the_same_both_ways(pair, seed):
    quick, plain = pair
    pick, done, before = random.Random(seed), [], written(quick)
    for step in range(18):
        kind, key, amount = pick.choice(KINDS), f"c{pick.randrange(1, 88)}", pick.choice([-90, -40, 35, 80])
        present = {cue.id for cue in plain.cues}
        if key not in present or kind == "merge" and f"c{int(key[1:]) + 1}" not in present or kind == "add" and f"new-{key}" in present:
            continue
        # 合併時兩句順序若已被拖亂，或太短，一般路徑也會拒絕；兩邊要一致。
        try:
            second = make(plain, kind, key, amount)
        except ValueError:
            with pytest.raises(ValueError):
                make(quick, kind, key, amount)
            continue
        first = make(quick, kind, key, amount)
        first.redo()
        second.redo()
        done.append((first, second))
        same(quick, plain)
    assert sum(isinstance(first, ManagedSplice) for first, _ in done) >= 3
    for pairs in reversed(done):
        for command in pairs:
            command.undo()
    assert not differences(same(quick, plain), before)


@pytest.mark.parametrize("start, end", [(-1, 900), (20_000, 20_049)])
def test_an_impossible_drag_is_left_to_the_ordinary_checks(pair, start, end):
    quick, _ = pair
    before = written(quick)
    assert prepare_intervals(quick, {"c3": (start, end, "S00")}, "調整") is None
    assert prepare_intervals(quick, {"c3": (100, 900, "S00"), "gone": (1, 900, "S00")}, "調整") is None
    assert not differences(written(quick), before)


def test_the_shortest_allowed_caption_and_the_very_beginning(pair):
    quick, plain = pair
    for project in pair:
        dragged(project, "c0", 0, 50).redo()
    same(quick, plain)
    assert (read_cue_by_id(quick, "c0").start_ms, read_cue_by_id(quick, "c0").end_ms) == (0, 50)


@pytest.mark.parametrize("kind", KINDS)
def test_the_edit_history_can_step_back_over_a_quick_edit(pair, kind):
    project, _ = pair
    _page, stack = workspace(project)
    start, before = head(project), content(project)
    command = make(project, kind, "c12", 70)
    assert isinstance(command, ManagedSplice)
    stack.push(command)
    end, after = head(project), content(project)
    assert differences(before, after)
    assert stack.checkout(start) and not differences(content(project), before)
    assert stack.checkout(end) and not differences(content(project), after)


def test_what_was_selected_comes_back_with_the_caption(pair):
    project, _ = pair
    runtime = state_for(project)
    runtime.selected_cue_id = "c12"
    command = make(project, "delete", "c12", 0)
    command.redo()
    assert runtime.selected_cue_id in {cue.id for cue in project.cues} | {""}
    command.undo()
    assert runtime.selected_cue_id == "c12"
