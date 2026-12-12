"""2026-12-09 (user): 后台导出 and 加入队列 — export in the background and go on editing.

The render queue can cancel, retry and clear jobs, reports an overall percent to
listeners, and takes over an export that is already running in the foreground.
"""
from __future__ import annotations

import threading
import time

from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue


def _job(tmp_path, name="out.mp4", duration=10.0):
    return RenderJob(str(tmp_path / "source.mp4"), str(tmp_path / "subtitles.ass"), str(tmp_path / name),
                     RenderSettings(encoder="libx264"), start_seconds=0.0, duration_seconds=duration)


def _wait(predicate, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_cancel_a_waiting_job_and_stop_the_running_one(tmp_path):
    release = threading.Event()
    started = threading.Event()

    def runner(_ffmpeg, job, *, progress, cancelled):
        started.set()
        while not cancelled():
            if release.wait(0.01):
                return
        raise InterruptedError

    queue = StudioRenderQueue(tmp_path / "ffmpeg.exe", store=RenderQueueStore(tmp_path / "q.json"), runner=runner)
    first = queue.enqueue(_job(tmp_path, "one.mp4"))
    second = queue.enqueue(_job(tmp_path, "two.mp4"))
    assert started.wait(3)
    assert queue.position(first.id) == 1 and queue.position(second.id) == 2
    assert queue.cancel(second.id)
    assert queue.cancel(first.id)
    assert _wait(lambda: [row["status"] for row in queue.summaries()] == ["Cancelled", "Cancelled"])
    queue.stop()
    assert [item.status for item in RenderQueueStore(tmp_path / "q.json").load()] == ["Cancelled", "Cancelled"]


def test_retry_remove_and_clear_finished(tmp_path):
    calls = []

    def runner(_ffmpeg, job, **_kwargs):
        calls.append(job.output_path)
        if len(calls) == 1:
            raise RuntimeError("encoder failed")

    queue = StudioRenderQueue(tmp_path / "ffmpeg.exe", store=RenderQueueStore(tmp_path / "q.json"), runner=runner)
    failed = queue.enqueue(_job(tmp_path, "a.mp4"))
    assert _wait(lambda: queue.summaries()[0]["status"] == "Failed")
    assert queue.summaries()[0]["error"] == "encoder failed"
    assert queue.retry(failed.id)
    assert _wait(lambda: queue.summaries()[0]["status"] == "Completed")
    assert queue.summaries()[0]["percent"] == 100.0
    other = queue.enqueue(_job(tmp_path, "b.mp4"))
    assert _wait(lambda: all(row["status"] == "Completed" for row in queue.summaries()))
    assert queue.remove(other.id) and len(queue.summaries()) == 1
    assert queue.clear_finished() == 1 and queue.summaries() == []
    queue.stop()


def test_listeners_hear_progress_with_an_overall_percent(tmp_path):
    def runner(_ffmpeg, job, *, progress, cancelled):
        for seconds in (2, 5, 8):
            progress({"stage": "encode", "out_time": f"00:00:0{seconds}.000000"})

    heard = []
    queue = StudioRenderQueue(tmp_path / "ffmpeg.exe", store=RenderQueueStore(tmp_path / "q.json"), runner=runner)
    queue.add_listener(lambda: heard.append([row["percent"] for row in queue.summaries()]))
    queue.enqueue(_job(tmp_path, duration=10.0))
    assert _wait(lambda: queue.summaries()[0]["status"] == "Completed")
    queue.stop()
    percents = [row[0] for row in heard if row]
    assert any(0 < value < 100 for value in percents)
    assert percents == sorted(percents) and percents[-1] == 100.0


def test_progress_is_not_written_to_disk_on_every_report(tmp_path, monkeypatch):
    saves = []

    class CountingStore(RenderQueueStore):
        def save(self, jobs):
            saves.append(len(jobs))
            super().save(jobs)

    def runner(_ffmpeg, job, *, progress, cancelled):
        for index in range(200):
            progress({"stage": "encode", "percent": str(index / 2)})

    queue = StudioRenderQueue(tmp_path / "ffmpeg.exe", store=CountingStore(tmp_path / "q.json"), runner=runner)
    queue.enqueue(_job(tmp_path))
    assert _wait(lambda: queue.summaries()[0]["status"] == "Completed")
    queue.stop()
    assert len(saves) < 20, f"{len(saves)} writes for 200 progress reports"


def test_adopted_foreground_export_holds_the_queue_until_it_finishes(tmp_path):
    ran = []

    def runner(_ffmpeg, job, **_kwargs):
        ran.append(job.output_path)

    queue = StudioRenderQueue(tmp_path / "ffmpeg.exe", store=RenderQueueStore(tmp_path / "q.json"), runner=runner)
    cancel = threading.Event()
    saved = []
    handle = queue.adopt(_job(tmp_path, "front.mp4"), cancel, progress={"stage": "encode", "percent": "40"},
                         on_success=lambda: saved.append(True))
    waiting = queue.enqueue(_job(tmp_path, "next.mp4"))
    time.sleep(0.3)
    assert ran == [], "a queued job started while the handed-over export was still running"
    rows = {row["id"]: row for row in queue.summaries()}
    assert rows[handle.id]["status"] == "Rendering" and rows[handle.id]["adopted"]
    assert rows[handle.id]["percent"] > 0
    assert queue.position(waiting.id) == 2
    assert queue.cancel(handle.id) and cancel.is_set()     # cancelling reaches the foreground worker
    handle.succeeded()                                      # (it finished before it saw the request)
    assert saved == [True]
    assert _wait(lambda: ran == [str(tmp_path / "next.mp4")])
    queue.stop()


def test_adopted_export_failure_and_cancel_are_recorded(tmp_path):
    queue = StudioRenderQueue(tmp_path / "ffmpeg.exe", store=RenderQueueStore(tmp_path / "q.json"),
                              runner=lambda *_a, **_k: None)
    bad = queue.adopt(_job(tmp_path, "bad.mp4"), threading.Event())
    bad.failed("disk full")
    stopped = queue.adopt(_job(tmp_path, "stop.mp4"), threading.Event())
    stopped.cancelled()
    rows = queue.summaries()
    assert [(row["status"], row["error"]) for row in rows] == [("Failed", "disk full"), ("Cancelled", "")]
    queue.stop()
