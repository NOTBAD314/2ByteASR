"""辨識在獨立程序裡跑。它怎麼結束，畫面與任務紀錄就要怎麼說：做完的不能說成失敗，沒做完的不能說成完成。

每個案例都真的開一個子程序，依指定方式結束。
"""
import json
import sys
import threading

import pytest

from twobyteasr.recognition import queue_process, task_journal
from twobyteasr.recognition.service import CancellationToken, RunOptions
from twobyteasr.recognition.task_journal import TaskJournal, read_record

CHILD = """
import json, os, sys, time
from twobyteasr.recognition import task_journal
from twobyteasr.recognition.task_journal import TaskJournal
request = json.loads(sys.stdin.readline())
steps = json.loads(os.environ["STEPS"])
journal = TaskJournal(request["options"]["job_id"], os.environ["TASKS"])
if not request["options"]["preview_only"]:
    journal.acquire()
def say(kind, value, **more):
    print(json.dumps(dict(kind=kind, value=value, **more)), flush=True)
def result():
    say("result", dict(elapsed_seconds=12.5, log_path="run.log", job_id="job", results=[
        dict(media_path=path, status="success", srt_path=path + ".srt") for path in request["paths"]]))
for step, value in steps:
    if step == "say":
        say(*value)
    elif step == "result":
        result()
    elif step == "text":
        print(value, flush=True)
    elif step == "journal":
        journal.finish(status=value, error="" if value in ("completed", "partial") else "磁碟已滿")
    elif step == "ready":
        say("console", "ready")
    elif step == "wait for cancel":
        while not os.path.exists(request["cancel_path"]):
            time.sleep(.02)
    elif step == "exit":
        sys.stdout.flush()
        os._exit(value)
"""


class Run:
    def __init__(self, folder, monkeypatch, steps, **options):
        self.root = folder / "tasks"
        monkeypatch.setattr(task_journal, "task_root", lambda: self.root)
        monkeypatch.setenv("TASKS", str(self.root))
        monkeypatch.setenv("STEPS", json.dumps(steps))
        monkeypatch.setattr(queue_process, "_command", lambda: [sys.executable, "-X", "utf8", "-c", CHILD])
        self.token, self.events, self.lines = CancellationToken(), [], []
        self.error = self.result = None
        try:
            self.result = queue_process.supervise(["a.mp4", "b.mp4"], RunOptions(job_id="job", **options), self.token, self.events.append, self.line)
        except RuntimeError as exc:
            self.error = str(exc)
        self.record = read_record(self.root / "job" / "task.json")

    def line(self, text, level="stdout"):
        self.lines.append((level, text))
        if text == "ready":
            threading.Timer(.05, self.token.cancel).start()


@pytest.mark.parametrize("steps", [
    [("result", 0), ("journal", "completed"), ("exit", 0)],
    [("journal", "completed"), ("result", 0), ("exit", 5)],
    [("journal", "partial"), ("result", 0), ("exit", 5)],
    [("journal", "completed"), ("result", 0), ("exit", 139)],
], ids=["normal", "crash while closing", "partial, crash while closing", "killed while closing"])
def test_a_saved_result_is_kept_even_if_the_process_then_crashes(tmp_path, monkeypatch, steps):
    run = Run(tmp_path, monkeypatch, steps)
    assert run.error is None
    assert [(row.media_path, row.status, row.srt_path) for row in run.result.results] == [
        ("a.mp4", "success", "a.mp4.srt"), ("b.mp4", "success", "b.mp4.srt")]
    assert (run.result.elapsed_seconds, run.result.log_path, run.result.job_id) == (12.5, "run.log", "job")
    assert run.record["status"] == next(value for step, value in steps if step == "journal")
    assert any("已保存" in text for _, text in run.lines) is (steps[-1][1] != 0), "異常結束要留下說明"


@pytest.mark.parametrize("steps, status, message", [
    ([("result", 0), ("exit", 5)], "interrupted", "00000005"),
    ([("exit", 7)], "interrupted", "00000007"),
    ([("exit", 0)], "interrupted", "异常退出"),
    ([("say", ("error", "模型檔案不完整")), ("exit", 1)], "failed", "模型檔案不完整"),
    ([("say", ("error", "模型檔案不完整")), ("journal", "failed"), ("exit", 1)], "failed", "模型檔案不完整"),
    ([("journal", "failed"), ("result", 0), ("say", ("error", "寫不進去")), ("exit", 3)], "failed", "寫不進去"),
], ids=["result never saved", "crash", "left without a result", "error", "error, already recorded", "result after a failure"])
def test_unfinished_work_is_never_called_done(tmp_path, monkeypatch, steps, status, message):
    run = Run(tmp_path, monkeypatch, steps)
    assert run.result is None and message in run.error
    assert run.record["status"] == status
    assert message in run.record["task"]["last_error"] or ("journal", "failed") in steps
    if ("journal", "failed") in steps:
        assert run.record["task"]["last_error"] == "磁碟已滿", "程序自己記下的原因不能被蓋掉"
    else:
        assert run.record["task"]["worker_exit_code"] == steps[-1][1]


@pytest.mark.parametrize("ending", [("exit", 1), ("exit", 0)])
def test_a_cancelled_run_says_so_for_every_file(tmp_path, monkeypatch, ending):
    run = Run(tmp_path, monkeypatch, [("ready", 0), ("wait for cancel", 0), ending])
    assert run.error is None and run.token.is_cancelled
    assert [(row.media_path, row.status, row.job_id) for row in run.result.results] == [("a.mp4", "cancelled", "job"), ("b.mp4", "cancelled", "job")]
    assert run.record["status"] == "cancelled" and run.result.successes == ()


def test_cancelling_after_the_result_was_saved_keeps_the_result(tmp_path, monkeypatch):
    run = Run(tmp_path, monkeypatch, [("ready", 0), ("wait for cancel", 0), ("journal", "completed"), ("result", 0), ("exit", 9)])
    assert [row.status for row in run.result.results] == ["success", "success"] and run.record["status"] == "completed"


@pytest.mark.parametrize("before", ["interrupted", "partial", "failed"])
@pytest.mark.parametrize("steps, message", [([("exit", 6)], "原任务保持不变"), ([("say", ("error", "讀不到上次的結果")), ("exit", 6)], "讀不到上次的結果")])
def test_a_preview_that_dies_leaves_the_task_as_it_was(tmp_path, monkeypatch, before, steps, message):
    """「先看看做到哪裡」只讀上次的結果；它自己當掉，不能改動上次的任務。"""
    task = TaskJournal("job", tmp_path / "tasks")
    task.create(["a.mp4", "b.mp4"], RunOptions(job_id="job"))
    task.acquire()
    task.finish(status=before, error="上次停在翻譯")
    task.close()
    saved = task.path.read_bytes()
    run = Run(tmp_path, monkeypatch, steps, preview_only=True)
    assert run.result is None and message in run.error
    assert task.path.read_bytes() == saved


def test_everything_the_process_says_reaches_the_screen_in_order(tmp_path, monkeypatch):
    event = dict(kind="stage", timestamp="t", label="辨識", stage_index=2, stage_total=5, payload={"done": 3})
    run = Run(tmp_path, monkeypatch, [
        ("say", ("console", "開始")), ("text", "WARNING: 函式庫自己印的一行"), ("say", ("event", event)), ("text", "{壞掉的 JSON"),
        ("journal", "completed"), ("result", 0), ("exit", 0)])
    assert run.lines == [("stdout", "開始"), ("stderr", "WARNING: 函式庫自己印的一行"), ("stderr", "{壞掉的 JSON")]
    (seen,) = run.events
    assert (seen.kind, seen.label, seen.stage_index, seen.stage_total, seen.payload) == ("stage", "辨識", 2, 5, {"done": 3})


def test_a_finished_run_leaves_nothing_running(tmp_path, monkeypatch):
    before = threading.active_count()
    run = Run(tmp_path, monkeypatch, [("journal", "completed"), ("result", 0), ("exit", 0)])
    assert run.result is not None and threading.active_count() <= before
    journal = TaskJournal("job", run.root)
    journal.acquire(resume=True)  # 沒有人還佔著這個任務
    journal.close()
