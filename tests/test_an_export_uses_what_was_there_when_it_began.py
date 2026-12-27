"""匯出字幕：用的是按下匯出那一刻的內容，之後再改也不影響；匯出程序當掉、卡住或取消時說得出原因、不留下程序與暫存檔，也不動到別人的檔案。"""
import copy
import enum
import os
import sys
import time
from collections import OrderedDict
from dataclasses import asdict

import pytest

from tests.test_every_subtitle_file_says_what_the_screen_says import project
from twobyteasr.exports.studio_subtitle_export import export_language_layers, export_subtitle_artifacts
from twobyteasr.exports.subtitle_export_task import SubtitleExportTask
from twobyteasr.exports.subtitle_snapshot import SubtitleSnapshot
from twobyteasr.projects.studio_runtime_state import state_for


class Colour(str, enum.Enum):
    RED = "red"


def document(work):
    data = work.to_dict()
    return {key: value for key, value in data.items() if key not in {"asr_evidence", "updated_at"}}


# --- 那一刻的內容 -----------------------------------------------------------

def test_later_edits_do_not_reach_an_export_that_already_began():
    work = project()
    before = document(work)
    snapshot = SubtitleSnapshot.capture(work)
    work.cues[0].text = "後來改的"
    work.cues[1].appearance_override["font_size"] = 99
    work.generation_metadata["translations"]["c1"] = "後來改的譯文"
    work.speakers[0].name = "後來改名"
    work.media_pool[0].video_metadata["fps"] = 1.0
    del work.cues[2]
    assert document(snapshot.materialize()) == before and snapshot.cue_count == 5
    first, second = snapshot.materialize(), snapshot.materialize()
    first.cues[0].text = "只改第一份"
    assert document(second) == before                                                                          # 兩次取出互不影響


def test_special_kinds_of_values_are_written_as_plain_ones():
    work = project()
    plain = document(SubtitleSnapshot.capture(work).materialize())
    work.studio_state["ui"] = OrderedDict(colour=Colour.RED, sizes=[Colour.RED, (1, 2.5, None)], flag=True, number=enum.IntEnum("Size", "BIG").BIG)
    copied = SubtitleSnapshot.capture(work).materialize().studio_state["ui"]
    assert copied == dict(colour="red", sizes=["red", (1, 2.5, None)], flag=True, number=1) and type(copied) is dict and type(copied["colour"]) is str and type(copied["number"]) is int
    del work.studio_state["ui"]
    assert document(SubtitleSnapshot.capture(work).materialize()) == plain
    work.studio_state["ui"] = {"inner": [{"window": object()}]}
    with pytest.raises(TypeError, match=r"studio_state\.ui\.inner\[0\]\.window"):
        SubtitleSnapshot.capture(work)


def test_an_unfinished_edit_cannot_be_exported():
    work = project()
    with state_for(work).transaction(work, action_id="編輯", dirty=0):
        with pytest.raises(RuntimeError, match="事务"):
            SubtitleSnapshot.capture(work)
    assert SubtitleSnapshot.capture(work).cue_count == 5


def test_only_the_evidence_the_lines_use_is_taken_along():
    work = project()
    work.cues[0].evidence_refs = ["heard-1"]
    work.asr_evidence = {"heard-1": {"words": [1]}, "cue-align:c2": {"words": [2]}, "in-receipt": {"words": [3]}, "not-used": {"words": [4]}}
    work.studio_state["caption_timeline"] = {"instances": {"c3": {"nested": [{"evidence_ref": "in-receipt"}]}}}
    assert set(SubtitleSnapshot.capture(work).materialize().asr_evidence) == {"heard-1", "cue-align:c2", "in-receipt"}
    assert len(work.asr_evidence) == 4


# --- 匯出程序 ---------------------------------------------------------------

def task_for(folder, **options):
    folder.mkdir(exist_ok=True)
    return SubtitleExportTask(SubtitleSnapshot.capture(project()), folder, "片", {"srt", "vtt"}, (), "combined", True, export_subtitle_artifacts, export_language_layers, **options)


def wait(task):
    assert task.done.wait(90)
    return task


@pytest.fixture
def worker(monkeypatch):
    """把匯出程序換成一段指定的程式。"""
    from twobyteasr.system import processes
    real, started = processes.popen_hidden_subprocess, []

    def use(code):
        def popen(command, **options):
            started.append(real([sys.executable, "-c", code], **options))
            return started[-1]
        monkeypatch.setattr(processes, "popen_hidden_subprocess", popen)
        return started

    return use


def files(folder):
    return sorted(path.name for path in folder.iterdir())


def leave(folder, task):
    """上一個程序當掉時留在輸出資料夾裡的暫存資料夾，另外放別的工作和使用者自己的東西。"""
    mine = [folder / f"{prefix}{task.work.task_id}-x1" for prefix in (".subtitle-export-", ".subtitle-layers-")]
    others = [folder / ".subtitle-export-0123-x1", folder / "片名"]
    for path in mine + others:
        path.mkdir()
        (path / "一半.srt").write_text("x", "utf-8")
    (folder / "片.srt").write_text("原本的字幕", "utf-8")
    return others


@pytest.mark.parametrize("code, says", [
    ("import sys; sys.stdin.buffer.read(); sys.stderr.write('磁碟壞了'); sys.exit(3)", "3"), ("import os; os._exit(9)", "9"),
    ("import sys; sys.stdin.buffer.read(); sys.stdout.buffer.write(b'not a reply')", ""), ("import sys; sys.stdin.buffer.read()", ""),
])
def test_a_crashed_export_says_so_and_leaves_nothing(tmp_path, worker, code, says):
    folder = tmp_path / "輸出"
    started, task = worker(code), task_for(folder)
    others = leave(folder, task)
    task.start()
    wait(task)
    assert isinstance(task.error, RuntimeError) and says in str(task.error) and task.exception_type and task.artifacts == ()
    assert started[0].poll() is not None and files(folder) == sorted(["片.srt", *(path.name for path in others)])
    assert (folder / "片.srt").read_text("utf-8") == "原本的字幕" and task.cleanup_leftovers == []
    if "磁碟壞了" in code:
        assert "磁碟壞了" in task.details


def test_a_cancelled_export_ends_its_program(tmp_path, worker):
    """程序只要看得到取消的記號就會停。"""
    code = "import sys, pickle, time, os\nrequest = pickle.loads(sys.stdin.buffer.read())\nend = time.time() + 60\nwhile time.time() < end and not os.path.exists(request['cancel_path']): time.sleep(.02)\nsys.exit(5 if os.path.exists(request['cancel_path']) else 6)"
    folder = tmp_path / "輸出"
    started, task = worker(code), task_for(folder)
    task.start()
    end = time.monotonic() + 30
    while not started and time.monotonic() < end:
        time.sleep(.01)
    time.sleep(.3)
    assert not task.done.is_set()
    task.cancel.set()
    wait(task)
    assert started[0].returncode == 5 and task.artifacts == () and task.error is not None and files(folder) == []


def test_cancelling_before_it_begins_starts_no_program(tmp_path, worker):
    started, task = worker("raise SystemExit(1)"), task_for(tmp_path / "輸出")
    task.cancel.set()
    task.start()
    wait(task)
    assert started == [] and task.exception_type == "SubtitleExportCancelled" and files(tmp_path / "輸出") == []


def test_the_real_program_writes_the_files_of_that_moment(tmp_path):
    folder = tmp_path / "輸出"
    folder.mkdir()
    work = project()
    direct = tmp_path / "直接"
    direct.mkdir()
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions
    expected = export_subtitle_artifacts(copy.deepcopy(work), direct, "片", SubtitleExportOptions(frozenset({"srt", "vtt"}), "combined"))
    task = SubtitleExportTask(SubtitleSnapshot.capture(work), folder, "片", {"srt", "vtt"}, (), "combined", True, export_subtitle_artifacts, export_language_layers)
    task.start()
    work.cues[0].text = "匯出途中又改"
    wait(task)
    assert task.error is None, task.details
    assert files(folder) == files(direct) and len(task.artifacts) == len(expected) == 2 and task.cue_count == 5
    for name in ("片.srt", "片.vtt"):
        assert (folder / name).read_bytes() == (direct / name).read_bytes()
    assert task.snapshot is None and task.worker_exit == 0
    with pytest.raises(OSError):
        os.kill(task.worker_pid, 0)
