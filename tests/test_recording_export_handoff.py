"""Foreground handoff must not walk the project's evidence under the worker lock."""
import json
import threading

import pytest

from twobyteasr.diagnostics.export_activity import ExportActivity, stalled_exports
from twobyteasr.exports.studio_render import RenderJob
from twobyteasr.exports.studio_render_queue import RenderQueueStore, RenderSnapshot, StudioRenderQueue


class Uncopyable(dict):
    def __deepcopy__(self, memo):
        raise AssertionError("walked a frozen document during handoff")


def test_checkpoint_once_without_traversing_project(tmp_path, monkeypatch):
    store = RenderQueueStore(tmp_path / "queue.json")
    queue = StudioRenderQueue("ffmpeg", store=store)
    data = {"cues": [{"text": '正文"},"job":{}\n👂'}], "evidence": [["长片"] * 50] * 100}
    job = RenderJob("", "", "A.mp4", duration_seconds=10, export_project_data=data)
    job._render_snapshot = RenderSnapshot(data)
    # Once encoded, not even a fallback json.dumps of the live project may run.
    job.export_project_data = Uncopyable(forbidden=object())
    calls = []
    write = store.save

    def save(rows):
        calls.append(len(rows))
        write(rows)

    monkeypatch.setattr(store, "save", save)
    handle = queue.adopt(job, threading.Event(), progress={"stage":"encode","percent":"20"})
    assert calls == [1]
    row = store.load(recover=False)[0]
    assert row.progress["percent"] == "20" and row.job.export_project_data == data
    assert row.status == "Rendering"
    handle.failed("simulated exit")
    second = queue.adopt(RenderJob("", "", "B.mp4"), threading.Event())
    second.cancelled()
    rows = store.load()
    assert [r.status for r in rows] == ["Failed", "Cancelled"]
    assert rows[0].job.export_project_data == data
    assert rows[1].job.export_project_data is None
    assert json.loads(store.path.read_text("utf-8"))["schema_version"] == 1


def test_failed_checkpoint_does_not_block_future_jobs(tmp_path, monkeypatch):
    store = RenderQueueStore(tmp_path / "q.json")
    queue = StudioRenderQueue("ffmpeg", store=store)
    job = RenderJob("", "", "test.mp4")
    with monkeypatch.context() as patch:
        def fail(rows):
            raise OSError("disk full")
        patch.setattr(store, "save", fail)
        with pytest.raises(OSError):
            queue.adopt(job, threading.Event(), on_success=lambda: None)
        with pytest.raises(OSError):
            queue.enqueue(job)
    assert queue.summaries() == []
    assert not queue._adopted and not queue._on_success and not queue._progress_meters
    queue.adopt(job, threading.Event()).succeeded()
    assert store.load()[0].status == "Completed"


def test_stall_record_has_bounded_private_context():
    from twobyteasr.diagnostics.gui_stall_watchdog import GuiStallWatchdog
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    watchdog = GuiStallWatchdog(app)
    run = ExportActivity(1359, 4198.482)
    try:
        for _ in range(20):
            run.progress({"stage": "prepare_subtitles"})
            run.progress({"stage": "encode"})
        run.handoff()
        run.progress({"stage":"sensitive/path", "message":"private text"})
        record = watchdog._record("GUI_STALL_ONGOING", 2200)
        row = record["exports"][-1]
        assert row["cues"] == 1359 and row["stage"] == "encode"
        assert len(row["recent"]) == 8 and row["recent"][-1] == "adopt"
        assert row["progress_age_s"] >= 0
        assert "sensitive" not in str(record) and "private text" not in str(record)
    finally:
        run.finish()
    assert stalled_exports() == {}


def test_recovered_queue_replays_owned_payload_and_preserves_it_on_retry(tmp_path):
    store = RenderQueueStore(tmp_path / "q.json")
    queue = StudioRenderQueue("ffmpeg", store=store)
    original = {"cues": [{"text": "第一次"}]}
    source = tmp_path / "source.mp4"
    source.write_bytes(b"clip")
    handle = queue.adopt(RenderJob(str(source), "", str(tmp_path / "A.mp4"),
                                   export_project_data=original), threading.Event())
    original["cues"][0]["text"] = "后来的编辑"
    seen = []
    finished = threading.Event()

    def runner(_ffmpeg, job, **kwargs):
        seen.append(job.export_project_data["cues"][0]["text"])
        job.export_project_data["cues"][0]["text"] = "临时"
        if len(seen) == 1:
            raise RuntimeError("test retry")

    queue.stop(cancel_current=True, interrupted=True)
    handle.cancelled()
    recovered = StudioRenderQueue("ffmpeg", store=store, runner=runner)
    recovered.add_listener(lambda: finished.set() if recovered.unfinished_count() == 0 else None)
    try:
        assert not recovered.read_only
        assert recovered.retry(handle.id)
        assert finished.wait(4)
        finished.clear()
        assert recovered.retry(recovered.summaries()[0]["id"])
        assert finished.wait(4)
        assert seen == ["第一次", "第一次"]
        assert store.load()[0].job.export_project_data["cues"][0]["text"] == "第一次"
    finally:
        recovered.stop()
