"""辨識任務記錄：不能把金鑰寫進硬碟；當掉、取消、部分完成都要如實記錄；繼續處理時用原本的設定和現在的金鑰；清理快取時不能刪到未完成任務要用的檔案。"""
import json
import os
import random
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from twobyteasr.recognition import task_journal as tasks
from twobyteasr.recognition.service import RunOptions
from twobyteasr.recognition.task_journal import TaskBusy, TaskJournal

SECRET = "sk-THIS-MUST-NOT-BE-SAVED"


@pytest.fixture
def media(tmp_path):
    path = tmp_path / "影片.mp4"
    path.write_bytes(b"film")
    return path


@pytest.fixture
def journal(tmp_path, media):
    settings = dict(models=dict(polish="m1"), polish=dict(api_key=SECRET, api_key_env="MY_KEY", base_url=f"https://user:{SECRET}@api.example.com/v1?token={SECRET}",
                                                          headers=dict(Authorization=SECRET), deep=[dict(access_token=SECRET, keep=1)]))
    job = uuid.uuid4().hex
    made = TaskJournal(job, tmp_path / "tasks").create([media, tmp_path / "missing.mp4"], RunOptions(job_id=job, settings_snapshot_json=json.dumps(settings)))
    yield made
    made.close()


def on_disk(journal):
    return json.loads(journal.path.read_text("utf-8"))


def test_no_secret_ever_reaches_the_disk(journal, tmp_path):
    journal.acquire()
    journal.event("queue_configured", dict(runtime_settings=dict(models=dict(polish="m2"), cloud=dict(secret_key=SECRET, password=SECRET, credential=SECRET, cookies=SECRET))))
    journal.event("stage_started", dict(index=1, label="辨識", error=dict(authorization=SECRET), resource=f"https://a:{SECRET}@host/x?sig={SECRET}#part"))
    journal.event("asr_language_request", dict(request_index=0, parameters=dict(language="ja"), model="m"))
    journal.event("language_guard_summary", dict(token=SECRET, kept=3))
    journal.event("queue_failed", dict(details=dict(api_key=SECRET, code=7), failure_stage="x", error="stopped"))
    journal.configure_run(RunOptions(job_id=journal.job_id, settings_snapshot_json=json.dumps(dict(polish=dict(api_key=SECRET, api_key_env="OTHER")))))
    journal.close()                       # Windows 不准讀別人鎖住的檔：先放開執行鎖，再把每個檔案都讀一遍
    files = [p for p in (tmp_path / "tasks").rglob("*") if p.is_file()]
    assert len(files) >= 4 and [p.name for p in files if SECRET in p.read_text("utf-8", "replace")] == []
    record = on_disk(journal)
    assert record["settings"]["models"] == dict(polish="m2") and record["settings"]["cloud"] == {}
    assert record["stages"][0]["resource"] == "https://host/x" and record["task"]["failure"] == dict(details=dict(code=7), failure_stage="x")
    assert record["task"]["language_requests"]["1"]["0"]["parameters"] == dict(language="ja")


def test_the_first_record_names_every_input(journal, media):
    record = on_disk(journal)
    present, missing = record["task"]["inputs"]
    assert present == dict(path=str(media), name="影片.mp4", size=4, mtime_ns=media.stat().st_mtime_ns)
    assert missing["name"] == "missing.mp4" and missing["input_error"] and "size" not in missing
    assert record["status"] == "queued" and record["media"] == present and record["settings"]["polish"]["api_key_env"] == "MY_KEY"
    assert record["settings"]["polish"]["base_url"] == "https://api.example.com/v1" and record["settings"]["polish"]["deep"] == [dict(keep=1)]


@pytest.mark.parametrize("ending,left", [("failed", "failed"), ("cancelled", "cancelled"), ("interrupted", "interrupted"), ("partial", "interrupted")])
def test_nothing_is_left_running_after_the_end(journal, ending, left):
    journal.acquire()
    journal.event("stage_started", dict(index=1, label="一")), journal.event("stage_completed", dict(index=1, label="一"))
    journal.event("stage_started", dict(index=2, label="二"))
    for name, state in (("a", "completed"), ("b", "running"), ("c", "retry"), ("d", "queued"), ("e", "failed")):
        journal.event("pipeline_work_progress", dict(work_id=name, label=name, state=state, done=1, total=2))
    assert on_disk(journal)["task"]["current_stage"] == "b；c；d"
    journal.finish(status=ending, error="原因")
    record = on_disk(journal)
    assert [s["status"] for s in record["stages"]] == ["completed", left]
    assert {k: w["state"] for k, w in record["task"]["work_items"].items()} == dict(a="completed", b=left, c=left, d=left, e="failed")
    assert record["status"] == record["task"]["attempts"][-1]["status"] == ending and record["task"]["last_error"] == "原因" and record["finished_at"]


def test_the_same_stage_of_another_file_is_its_own_row(journal):
    journal.acquire()
    journal.event("media_started", dict(media_index=1, media_path="a")), journal.event("stage_started", dict(index=1, label="一"))
    journal.event("stage_completed", dict(index=1, label="一", pending_ranges=[[0, 5]]))
    assert on_disk(journal)["stages"][0]["status"] == "partial" and on_disk(journal)["stages"][0]["pending_ranges"] == [[0, 5]]
    journal.event("stage_started", dict(index=1, label="一"))
    assert "pending_ranges" not in on_disk(journal)["stages"][0], "重做時不再顯示上次剩下的"
    journal.event("stage_completed", dict(index=1, label="一"))
    journal.event("media_started", dict(media_index=2, media_path="b")), journal.event("stage_started", dict(index=1, label="一"))
    journal.event("stage_failed", dict(index=1, error="壞了"))
    record = on_disk(journal)
    assert [(s["media_index"], s["status"]) for s in record["stages"]] == [(1, "completed"), (2, "failed")] and record["task"]["last_error"] == "壞了" and record["task"]["current_input"] == "b"


def test_working_time_adds_up_over_attempts(journal, monkeypatch):
    clock = [1000.]
    monkeypatch.setattr(tasks.time, "time", lambda: clock[0])
    journal.acquire()
    clock[0] += 30
    journal.event("stage_started", dict(index=1))
    assert on_disk(journal)["result"]["elapsed_seconds"] == 30
    clock[0] += 5
    assert tasks.report_payload(journal.path)["result"]["elapsed_seconds"] == 35 == tasks.history_report(journal.path)[0]["result"]["elapsed_seconds"]
    journal.finish(status="partial")
    journal.close()
    clock[0] += 10_000
    assert tasks.report_payload(journal.path)["result"]["elapsed_seconds"] == 35, "停著的時間不算"
    journal.acquire(resume=True)
    clock[0] += 7
    assert tasks.report_payload(journal.path)["result"]["elapsed_seconds"] == 42
    journal.finish(status="completed")
    record = on_disk(journal)
    assert record["result"]["elapsed_seconds"] == 42 and [a["status"] for a in record["task"]["attempts"]] == ["partial", "completed"] and [a["resume"] for a in record["task"]["attempts"]] == [False, True]


def test_a_stopped_task_starts_again_only_when_asked(journal):
    journal.acquire()
    journal.event("queue_failed", dict(error="上次的錯"))
    journal.finish(status="failed", error="上次的錯")
    journal.close()
    with pytest.raises(TaskBusy):
        journal.acquire()
    assert on_disk(journal)["status"] == "failed"
    journal.acquire(resume=True)
    record = on_disk(journal)
    assert record["status"] == "running" and record["task"]["last_error"] == "" and "finished_at" not in record
    with pytest.raises(TaskBusy):
        TaskJournal(journal.job_id, journal.directory.parent).acquire(resume=True)


def test_a_dead_task_is_interrupted_and_a_living_one_is_not(tmp_path, media):
    """真的開一個程序拿著任務，活著時不動它，殺掉後才標成中斷。"""
    root, job = tmp_path / "tasks", uuid.uuid4().hex
    script = ("import sys,time\nfrom twobyteasr.recognition.task_journal import TaskJournal\nfrom twobyteasr.recognition.service import RunOptions\n"
              f"j=TaskJournal({job!r},{str(root)!r}).create([{str(media)!r}],RunOptions(job_id={job!r})).acquire()\n"
              "j.event('stage_started',dict(index=1,label='一'))\nprint('ready',flush=True)\ntime.sleep(60)")
    process = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, cwd=Path(__file__).resolve().parents[1])
    try:
        assert process.stdout.readline().strip() == b"ready"
        path = root / job / "task.json"
        assert tasks.reconcile(path)["status"] == "running" == json.loads(path.read_text("utf-8"))["status"]
        with pytest.raises(TaskBusy):
            tasks.resume_options(path, {})
    finally:
        process.kill()
        process.wait()
    row = tasks.reconcile(path)
    assert row["status"] == "interrupted" and row["stages"][0]["status"] == "interrupted" and json.loads(path.read_text("utf-8"))["status"] == "interrupted"


def test_resuming_uses_the_tasks_own_settings_and_todays_keys(journal, media):
    journal.acquire()
    journal.finish(status="partial")
    journal.close()
    options, paths = tasks.resume_options(journal.path, dict(models=dict(polish="another"), polish=dict(api_key="today", api_key_env="X", extra=1)))
    settings = json.loads(options.settings_snapshot_json)
    assert settings["models"]["polish"] == "m1" and settings["polish"]["api_key"] == "today" and settings["polish"]["api_key_env"] == "MY_KEY" and settings["polish"]["extra"] == 1
    assert options.job_id == journal.job_id and options.resume is True and options.retry_incomplete is True and paths[0] == str(media)
    journal.acquire(resume=True)
    journal.finish(status="cancelled")
    journal.close()
    assert tasks.resume_options(journal.path, {})[0].retry_incomplete is False
    reference = on_disk(journal)["task"]["configuration"]
    (journal.directory / reference["file"]).write_text("{}", "utf-8")
    with pytest.raises(ValueError, match="校验失败"):
        tasks.resume_options(journal.path, {})


def test_a_record_copied_from_another_task_is_refused(journal, tmp_path):
    other = tmp_path / "tasks" / "another"
    other.mkdir()
    (other / "task.json").write_bytes(journal.path.read_bytes())
    with pytest.raises(ValueError):
        tasks.read_record(other / "task.json")


def test_a_kept_result_is_used_only_for_the_same_input(journal):
    for number in range(3):
        journal.publish("翻譯", dict(text=[f"第 {number}"]), dict(model="m", number=number))
    assert [journal.load_artifact("翻譯", dict(model="m", number=n)) for n in (0, 1, 2, 3)] == [dict(text=["第 0"]), dict(text=["第 1"]), dict(text=["第 2"]), None]
    assert journal.load_artifact("別的", dict(model="m", number=0)) is None
    assert journal.load_artifact("翻譯", dict(number=2, model="m")) == dict(text=["第 2"]), "欄位順序不影響"
    path = Path(on_disk(journal)["task"]["artifacts"]["翻譯"]["path"])
    path.write_text(path.read_text("utf-8").replace("第 2", "第 9"), "utf-8")
    assert journal.load_artifact("翻譯", dict(model="m", number=2)) is None, "被改過的不能用"


def test_a_saved_project_that_moved_is_followed(journal, tmp_path, monkeypatch):
    monkeypatch.setattr(tasks, "task_root", lambda: tmp_path / "tasks")
    old, new, other = (tmp_path / f"{n}.2byteproj" for n in ("old", "new", "other"))
    journal.acquire()
    journal.event("studio_project_saved", dict(project_path=str(old), cue_count=12))
    journal.record["task"]["results"] = [dict(project_path=str(old)), dict(project_path=str(other)), "壞的"]
    journal.finish(status="completed")
    assert tasks.redirect_project_output(journal.job_id, old, new) is False, "還有人在處理時不動"
    journal.close()
    assert tasks.redirect_project_output(journal.job_id, other.with_name("nothing"), new) is False and tasks.redirect_project_output("", old, new) is False
    assert tasks.redirect_project_output(journal.job_id, tmp_path / "x" / ".." / "old.2byteproj", new) is True
    record = on_disk(journal)
    assert record["result"] | {"elapsed_seconds": 0} == dict(cue_count=12, outputs=dict(project=str(new)), elapsed_seconds=0)
    assert record["task"]["results"] == [dict(project_path=str(new)), dict(project_path=str(other)), "壞的"]


def test_cleaning_up_never_touches_what_an_unfinished_task_needs(journal, tmp_path):
    cache = tmp_path / "cache" / "one.json"
    cache.parent.mkdir()
    cache.write_bytes(b"{}")
    journal.acquire()
    journal.event("cache_write", dict(path=str(cache), stage="asr")), journal.event("cache_write", dict(path=str(cache.with_name("gone.json"))))
    journal.event("task_cache_prepared", dict(cache_dir=str(tmp_path / "whole"), identity=dict(a=1)))
    journal.event("asr_shard_ready", dict(index=3, raw_result_path=str(tmp_path / "paid" / "raw" / "3.json")))
    journal.event("remote_task_accepted", dict(request_key="k", state_path=str(tmp_path / "cloud" / "state" / "k.json")))
    kept = tasks.protected_paths(tmp_path / "tasks")
    assert kept == {str(cache), str(tmp_path / "whole"), str(tmp_path / "paid"), str(tmp_path / "cloud")}
    journal.finish(status="completed")
    assert tasks.protected_paths(tmp_path / "tasks") == set()


@pytest.mark.parametrize("seed", range(20))
def test_the_fast_check_agrees_with_the_plain_one(seed, tmp_path):
    pick = random.Random(seed)
    path = lambda depth: os.path.join(str(tmp_path), *(pick.choice(["a", "b", "ab", "a b", "Ａ"]) for _ in range(depth)))
    kept = [path(pick.randrange(1, 4)) + pick.choice(["", os.sep]) for _ in range(pick.randrange(0, 5))]
    check = tasks.dependency_matcher(kept)
    for _ in range(200):
        one = path(pick.randrange(1, 6))
        inside = any(Path(one) == Path(k) or Path(k) in Path(one).parents for k in kept)
        assert check(one) is inside is tasks.depends_on(one, kept), (one, kept)


def test_the_list_shows_every_other_task_when_one_is_damaged(journal, tmp_path):
    root = tmp_path / "tasks"
    (root / "broken").mkdir()
    (root / "broken" / "task.json").write_text("{", "utf-8")
    journal.acquire(), journal.finish(status="completed"), journal.close()
    journal.path.unlink()
    assert (journal.directory / "task.previous.json").is_file()
    assert set(tasks.history_paths(root)) == {journal.path, root / "broken" / "task.json"}
    assert tasks.read_record(journal.path)["job_id"] == journal.job_id, "由前一份補回來"


@pytest.mark.parametrize("states,ending", [(["success"], "completed"), (["success", "skipped"], "completed"), (["no_speech"], "no_speech"), (["empty_result"], "empty_result"),
                                           (["needs_recovery"], "needs_recovery"), (["success", "failed"], "partial"), (["failed", "failed"], "failed"), (["failed", "cancelled"], "cancelled"),
                                           (["success", "needs_recovery"], "partial"), (["degraded_success"], "partial"), ([], "failed")])
def test_the_whole_task_says_what_its_files_say(journal, tmp_path, states, ending):
    from twobyteasr.recognition.service import MediaResult
    import dataclasses
    needed = {f.name: "" for f in dataclasses.fields(MediaResult) if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING}
    rows = [MediaResult(**dict(needed, status=state)) for state in states]
    if states == ["no_speech"]:
        (tmp_path / "report.json").write_text(json.dumps(dict(status="no_speech")), "utf-8")
        rows = [dataclasses.replace(rows[0], report_json_path=str(tmp_path / "report.json"))]
    journal.acquire()
    journal.finish(rows)
    record = on_disk(journal)
    assert record["status"] == ending and (bool(record["task"]["last_error"]) is (not states))
