"""時間修改紀錄：把紀錄從頭照做一遍，要得到和工程一模一樣的時間——每一步、復原、重做、刪除都不能漏，磁碟暫時寫不進去也不能少一行。"""
import json
import os
import random
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.projects.timing_journal import TimingJournal, journal_path
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, SetCuesPresentationCommand, add_cue_command, delete_cues_command, merge_cues_command, split_cue_command


@pytest.fixture
def open_project(tmp_path):
    QApplication.instance() or QApplication([])
    opened = []

    def make(count, path=None):
        project = SubtitleProject(media=StudioMedia("", duration_ms=count * 2000 + 9000), speakers=[StudioSpeaker("A")],
                                  cues=[StudioCue(f"c{n}", n * 2000, n * 2000 + 1500, f"第{n}句「話」\\n\U0001f600", "A") for n in range(count)])
        project.validate()
        ensure_independent_captions(project)
        where = [path or tmp_path / "工程.2byteproj"]
        journal = TimingJournal(project, lambda: where[0])
        state_for(project).subscribe(journal.consume)
        opened.append(journal)
        return project, journal, where
    yield make
    for journal in opened:
        journal.close()


def lines(path):
    target = journal_path(path)
    return [json.loads(line) for line in target.read_bytes().splitlines()] if target.is_file() else []


def times(project):
    return {cue.id: [cue.start_ms, cue.end_ms] for cue in project.cues}


def replay(start, rows):
    now = dict(start)
    for row in rows:
        assert now.get(row["cue"]) == row["before"], "紀錄的修改前要接得上"
        assert row["before"] != row["after"]
        if row["after"] is None:
            del now[row["cue"]]
        else:
            now[row["cue"]] = row["after"]
    return now


def change(project, pick):
    cue, other = pick.sample(list(project.cues)[:12], 2)
    kind = pick.choice(["time", "time", "text", "both", "style", "split", "merge", "delete", "add"])
    if kind in ("time", "both"):
        values = dict(start_ms=max(0, cue.start_ms + pick.choice([0, -120, 80])), end_ms=cue.end_ms + pick.choice([0, 50, 200]))
        return SetCueFieldsCommand(project, cue.id, dict(values, **(dict(text=cue.text + "改") if kind == "both" else {})), "時間")
    if kind == "text":
        return SetCueFieldsCommand(project, cue.id, dict(text="新的" + cue.text), "文字")
    if kind == "style":
        return SetCuesPresentationCommand(project, [cue.id], style_id=project.styles[0].id, effect_id="none", text="樣式")
    if kind == "split" and len(cue.text) > 2:
        return split_cue_command(project, cue.id, (cue.start_ms + cue.end_ms) // 2, cue.text[:1], cue.text[1:])
    if kind == "merge":
        at = [c.id for c in project.cues].index(cue.id)
        if at + 1 < len(project.cues):
            return merge_cues_command(project, [cue.id, project.cues[at + 1].id])
    if kind == "delete":
        return delete_cues_command(project, [cue.id, other.id])
    return add_cue_command(project, StudioCue(f"new-{pick.random()}", pick.randrange(0, 20_000), 21_000, "新", "A"))


@pytest.mark.parametrize("count", [20, 90])
@pytest.mark.parametrize("seed", range(8))
def test_the_record_replays_to_the_same_times(open_project, seed, count):
    project, journal, where = open_project(count)
    pick, stack = random.Random(seed), QUndoStack()
    first, done = times(project), 0
    for _ in range(40):
        if pick.random() < .3 and stack.canUndo():
            stack.undo()
        elif pick.random() < .3 and stack.canRedo():
            stack.redo()
        else:
            before = times(project)
            stack.push(change(project, pick))
        journal.flush(timeout=20)
        rows = lines(where[0])
        assert replay(first, rows) == times(project)
        now, done = rows[done:], len(rows)
        assert len({row["revision"] for row in now}) <= 1 and len({row["action"] for row in now}) <= 1
        texts = {cue.id: cue.text for cue in project.cues}
        assert all(row["text"] == texts.get(row["cue"], "")[:24] and row["t"] and row["project"] == str(where[0]) for row in now)


def test_only_time_changes_are_written(open_project):
    project, journal, where = open_project(5)
    stack = QUndoStack()
    stack.push(SetCueFieldsCommand(project, "c1", dict(text="別的字"), "文字"))
    stack.push(SetCuesPresentationCommand(project, ["c1"], style_id=project.styles[0].id, effect_id="none", text="樣式"))
    journal.flush(timeout=20)
    assert lines(where[0]) == []
    stack.push(SetCueFieldsCommand(project, "c1", dict(end_ms=3600), "時間"))
    journal.flush(timeout=20)
    assert [(r["cue"], r["before"], r["after"], r["text"]) for r in lines(where[0])] == [("c1", [2000, 3500], [2000, 3600], "別的字")]


def test_nothing_is_lost_while_the_disk_cannot_be_written(open_project, monkeypatch):
    project, journal, where = open_project(5)
    first, stack, real = times(project), QUndoStack(), Path.open
    broken = [True]

    def failing(self, mode="r", *args, **kwargs):
        stream = real(self, mode, *args, **kwargs)
        if broken[0] and self.suffix == ".jsonl" and "a" in mode:
            class Full:
                def __enter__(self): return self
                def __exit__(self, *a): stream.close()
                def write(self, data): return stream.write(data[:len(data) // 2])
                def flush(self): stream.flush(); raise OSError(28, "No space left on device")
                def __getattr__(self, name): return getattr(stream, name)
            return Full()
        return stream
    monkeypatch.setattr(Path, "open", failing)
    for number in range(4):
        stack.push(SetCueFieldsCommand(project, f"c{number}", dict(start_ms=number * 2000 + 40), "時間"))
        journal.flush(timeout=20)
    assert lines(where[0]) == [], "寫到一半的那行要收掉"
    broken[0] = False
    stack.undo()
    journal.flush(timeout=20)
    rows = lines(where[0])
    assert [row["cue"] for row in rows] == ["c0", "c1", "c2", "c3", "c3"] and replay(first, rows) == times(project)


def test_a_new_project_is_written_once_it_has_a_place(open_project, tmp_path):
    project, journal, where = open_project(5)
    where[0] = None
    stack, folder = QUndoStack(), journal_path("x").parent
    earlier = set(folder.glob("*"))
    stack.push(SetCueFieldsCommand(project, "c1", dict(end_ms=3600), "時間"))
    journal.flush(timeout=20)
    assert set(folder.glob("*")) == earlier
    where[0] = tmp_path / "先.2byteproj"
    stack.push(SetCueFieldsCommand(project, "c2", dict(end_ms=5600), "時間"))
    journal.flush(timeout=20)
    assert [row["cue"] for row in lines(where[0])] == ["c1", "c2"]
    old, where[0] = where[0], tmp_path / "另存.2byteproj"
    stack.push(SetCueFieldsCommand(project, "c3", dict(end_ms=7600), "時間"))
    journal.close()
    assert [row["cue"] for row in lines(old)] == ["c1", "c2"] and [row["cue"] for row in lines(where[0])] == ["c3"]
    assert journal_path(old) != journal_path(where[0]) and journal_path(old) != journal_path(tmp_path / "x" / old.name), "不同資料夾的同名工程不能混在一起"


def test_closing_waits_for_the_last_change(open_project):
    project, journal, where = open_project(5)
    stack = QUndoStack()
    for number in range(200):
        stack.push(SetCueFieldsCommand(project, "c1", dict(end_ms=3500 + number + 1), "時間"))
    journal.close(timeout=60)
    rows = lines(where[0])
    assert len(rows) == 200 and rows[-1]["after"] == times(project)["c1"]
    assert journal.flush() is None and journal.close() is None
