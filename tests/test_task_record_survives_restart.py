"""程式重開後以同一個任務編號繼續：已付費的雲端請求、完成的階段與快取都不能歸零。"""
import json

import pytest

from twobyteasr.recognition.service import RunOptions
from twobyteasr.recognition.task_journal import TaskBusy, TaskJournal, read_record


@pytest.fixture
def media(tmp_path):
    path = tmp_path / "source.wav"
    path.write_bytes(b"original input")
    return path


def journal(tmp_path, media, *others):
    options = RunOptions(job_id="task1", settings_snapshot_json=json.dumps({"models": {"group_model": "chosen"}}))
    return TaskJournal("task1", tmp_path / "tasks").create([str(media), *map(str, others)], options)


def work(running, tmp_path):
    cache = tmp_path / "shard0.json"
    cache.write_text('{"text": "已辨識"}', "utf-8")
    running.event("media_started", {"media_index": 1, "media_path": "source.wav"})
    running.event("stage_started", {"index": 1, "label": "雲端辨識"})
    running.event("remote_task_accepted", {"request_key": "0", "remote_task_id": "paid-123"})
    running.event("cache_write", {"path": str(cache), "stage": "asr"})
    running.event("stage_completed", {"index": 1, "label": "雲端辨識"})
    return cache


def test_opening_the_same_task_again_keeps_everything_already_done(tmp_path, media):
    first = journal(tmp_path, media).acquire()
    cache = work(first, tmp_path)
    first.close()

    again = journal(tmp_path, media)
    for record in (again.record, read_record(again.path)):
        assert record["task"]["submissions"]["0"]["remote_task_id"] == "paid-123"
        assert record["task"]["cache_files"][str(cache)]["bytes"] == cache.stat().st_size
        assert [(stage["label"], stage["status"]) for stage in record["stages"]] == [("雲端辨識", "completed")]
    with pytest.raises(TaskBusy):  # 已經做過的任務不能被當成新任務重跑
        again.acquire()
    again.acquire(resume=True)
    try:
        assert len(again.record["task"]["attempts"]) == 2
    finally:
        again.close()


def test_a_new_task_remembers_which_file_it_was_given(tmp_path, media):
    missing = tmp_path / "gone.wav"
    inputs = read_record(journal(tmp_path, media, missing).path)["task"]["inputs"]
    stat = media.stat()
    assert (inputs[0]["path"], inputs[0]["size"], inputs[0]["mtime_ns"]) == (str(media), stat.st_size, stat.st_mtime_ns)
    assert "input_error" not in inputs[0]
    # 找不到的檔案也要留在任務裡並說明原因，不能默默少一個。
    assert inputs[1]["path"] == str(missing) and inputs[1]["input_error"]
