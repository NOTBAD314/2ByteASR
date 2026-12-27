"""任務中斷後「先看已完成的部分」：只能放進確實完成、內容沒有損壞、而且是目前版本的分片。"""
import json
import shutil
import wave

import pytest

import subtitle_core as core
from twobyteasr.projects.studio_project import load_project
from twobyteasr.recognition import partial_result
from twobyteasr.recognition.service import RunOptions
from twobyteasr.recognition.streaming_recognition import _digest
from twobyteasr.recognition.task_journal import TaskJournal, read_record


@pytest.fixture
def task(tmp_path):
    media = tmp_path / "source.wav"
    with wave.open(str(media), "wb") as sound:
        sound.setnchannels(1), sound.setsampwidth(2), sound.setframerate(16000)
        sound.writeframes(b"\0\0" * 16000 * 40)
    running = TaskJournal("partial1").create([str(media)], RunOptions(job_id="partial1")).acquire()
    cache = tmp_path / "cache"
    (cache / "ready-shards").mkdir(parents=True)
    running.event("task_cache_prepared", {"cache_dir": str(cache), "identity": {}})
    yield running, cache / "ready-shards"
    if running.path.exists():
        running.path.unlink()
    shutil.rmtree(running.directory / "partial-result", ignore_errors=True)   # 同一個編號會沿用留下的預覽工程


def shard(folder, running, index, text, version="v1", status="ready_shard_completed", saved_version=None):
    start = index * 10.0
    segment = core.SpeechSegment(segment_id=1, start=start, end=start + 2, text=text, confidence=.9, words=[], speaker="S00")
    cue = core.SubtitleCue(cue_id=100 * (index + 1), start=start, end=start + 2, text=text, speaker="S00")
    data = dict(index=index, segments=core.serialize_segments([segment]), cues=core.serialize_cues([cue]), translation={})
    path = folder / f"r{index + 1:03}-{version}.json"
    path.write_text(json.dumps(dict(version=saved_version or version, checksum=_digest(data), data=data), ensure_ascii=False), "utf-8")
    path.with_name(path.stem + "-input.json").write_text("[]", "utf-8")
    running.event(status, {"shard_id": f"r{index + 1:03}", "input_version": version, "cues": 1})
    return path


def shown(result):
    return [(cue.start_ms, cue.end_ms, cue.text) for cue in load_project(result.results[0].project_path).cues]


def results_of(running):
    running.close()
    return partial_result.build("partial1")


def test_finished_parts_are_shown_and_the_task_stays_unfinished(task):
    running, folder = task
    shard(folder, running, 2, "第三段")
    shard(folder, running, 0, "第一段")
    result = results_of(running)
    assert shown(result) == [(0, 2000, "第一段"), (20000, 22000, "第三段")]
    assert result.results[0].status == "degraded_success" and result.results[0].error
    saved = load_project(result.results[0].project_path)
    assert saved.generation_metadata["recognition_partial"]["complete"] is False
    assert saved.generation_metadata["recognition_partial"]["ranges"] == [[0.0, 2.0], [20.0, 22.0]]
    record = read_record(running.path)
    assert record["result"]["cue_count"] == 2
    assert record["status"] not in ("completed", "partial")


def damaged(path):
    path.write_text(path.read_text("utf-8").replace("壞掉", "改過"), "utf-8")


def cut_short(path):
    path.write_text(path.read_text("utf-8")[:60], "utf-8")


def without_input(path):
    path.with_name(path.stem + "-input.json").unlink()


@pytest.mark.parametrize("spoil, options", [
    (damaged, {}), (cut_short, {}), (without_input, {}), (None, dict(status="ready_shard_failed")),
    (None, dict(status="ready_shard_queued")), (None, dict(saved_version="v0"))],
    ids=["changed on disk", "cut short", "no input record", "failed", "still queued", "older version"])
def test_a_part_that_cannot_be_trusted_is_left_out(task, spoil, options):
    running, folder = task
    shard(folder, running, 0, "第一段")
    path = shard(folder, running, 1, "壞掉的一段", **options)
    if spoil:
        spoil(path)
    assert shown(results_of(running)) == [(0, 2000, "第一段")]


def test_nothing_usable_is_said_plainly(task):
    running, folder = task
    damaged(shard(folder, running, 0, "壞掉的一段"))
    with pytest.raises(ValueError):
        results_of(running)
