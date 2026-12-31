"""Cross-session queue behaviour. All files belong to the individual test."""
import json
import subprocess
import sys
import threading
import time

import pytest

from twobyteasr.exports.studio_render import RenderJob
from twobyteasr.exports.studio_render_queue import QueuedRenderJob, StudioRenderQueue, RenderQueueStore


def job(root, out="out.mp4"):
    source = root / "source.mp4"
    source.write_bytes(b"source")
    return RenderJob(str(source), "", str(root / out))


@pytest.mark.parametrize("cancelled", [False, True])
def test_crashed_owner_leaves_no_execution_rights(tmp_path, cancelled):
    # os._exit bypasses stop() and all Python destructors.
    script = """
import os, sys, threading
from twobyteasr.exports.studio_render import RenderJob
from twobyteasr.exports.studio_render_queue import StudioRenderQueue, RenderQueueStore
q = StudioRenderQueue('ffmpeg', store=RenderQueueStore(sys.argv[1]))
handle = q.adopt(RenderJob(sys.argv[2], '', sys.argv[3]), threading.Event())
if sys.argv[4] == "True":
    assert q.cancel(handle.id)
os._exit(41)
"""
    store = RenderQueueStore(tmp_path / "q.json")
    source = job(tmp_path)
    process = subprocess.run([sys.executable, "-c", script, str(store.path), source.media_path,
                              source.output_path, str(cancelled)], timeout=12)
    assert process.returncode == 41
    ran = []
    q = StudioRenderQueue("ffmpeg", store=store, runner=lambda f, j, **k: ran.append(j.output_path))
    row, = q.summaries()
    assert row["status"] == ("Cancelled" if cancelled else "Interrupted")
    assert not row["restart_error"] and not list(tmp_path.glob("*.cancel"))
    q.enqueue(job(tmp_path, "other.mp4"))
    deadline = time.monotonic() + 3
    while q.unfinished_count() and time.monotonic() < deadline:
        time.sleep(.01)
    assert ran == [str(tmp_path / "other.mp4")]
    assert q.remove(row["id"])
    q.stop()
    assert [i.status for i in store.load()] == ["Completed"]


def test_old_requeued_and_damaged_records_are_independent(tmp_path):
    store = RenderQueueStore(tmp_path / "q.json")
    out = tmp_path / "keep.mp4"
    out.write_bytes(b"keep")
    old = QueuedRenderJob(job(tmp_path, out.name), error="Recovered after an interrupted application session")
    valid = QueuedRenderJob(job(tmp_path), progress={"overall_percent": "oops"}, status="Rendering")
    store.path.write_text(json.dumps(dict(schema_version=1, jobs=[old.to_dict(), None, valid.to_dict()])))
    q = StudioRenderQueue("ffmpeg", store=store)
    assert [r["status"] for r in q.summaries()] == ["Failed", "Failed", "Interrupted"]
    assert not q.retry(old.id)
    assert q.remove(old.id)
    assert q.remove(q.summaries()[0]["id"])
    assert out.read_bytes() == b"keep" and (tmp_path / "source.mp4").read_bytes() == b"source"
    assert len(list(tmp_path.glob("*.bak"))) == 1
    q.stop()
    assert [i.id for i in store.load()] == [valid.id]


def test_live_owner_pause_cancel_and_no_duplicate_handoff(tmp_path):
    store = RenderQueueStore(tmp_path / "q.json")
    owner = StudioRenderQueue("ffmpeg", store=store)
    cancel = threading.Event()
    handle = owner.adopt(job(tmp_path), cancel)
    with pytest.raises(FileExistsError):
        owner.adopt(job(tmp_path), cancel)
    observer = StudioRenderQueue("ffmpeg", store=RenderQueueStore(store.path))
    assert observer.read_only and observer.summaries()[0]["status"] == "Rendering"
    with pytest.raises(RuntimeError):
        observer.enqueue(job(tmp_path, "other.mp4"))
    waiting = owner.enqueue(job(tmp_path, "wait.mp4"))
    assert owner.pause(waiting.id)
    assert owner.cancel(handle.id) and cancel.is_set()
    assert [i.status for i in store.load()] == ["Cancelling", "Paused"]
    handle.cancelled()
    handle.succeeded()
    owner.stop()
    observer.refresh_owner()
    assert not observer.read_only
    assert [r["status"] for r in observer.summaries()] == ["Cancelled", "Paused"]
    assert observer.cancel(waiting.id)
    observer.stop()


def test_recovery_preserves_broken_file_and_refuses_bad_snapshot(tmp_path):
    store = RenderQueueStore(tmp_path / "q.json")
    store.path.write_bytes(b'{"jobs":[')
    q = StudioRenderQueue("ffmpeg", store=store)
    assert q.summaries()[0]["status"] == "Failed"
    assert q.clear_finished() == 1
    q.stop()
    assert next(tmp_path.glob("*.bak")).read_bytes() == b'{"jobs":['
    source = job(tmp_path)
    source.export_context["project_revision"] = "sha256:damaged"
    store.save([QueuedRenderJob(source, status="Rendering")])
    row, = store.load()
    assert row.status == "Failed" and "快照" in row.error


def test_handoff_storage_error_does_not_steal_foreground(tmp_path, monkeypatch):
    store = RenderQueueStore(tmp_path / "q.json")
    q = StudioRenderQueue("ffmpeg", store=store)
    def fail(_):
        raise PermissionError("busy")
    monkeypatch.setattr(store, "save", fail)
    with pytest.raises(PermissionError):
        q.adopt(job(tmp_path), threading.Event())
    assert not q.summaries() and not q._adopted
    q.stop()


def test_interrupted_audio_uses_its_own_fingerprint(tmp_path):
    import hashlib
    source = job(tmp_path, "audio.wav")
    source.settings.output_kind = "audio"
    source.settings.container = "wav"
    source.audio_graph = {"version": 1, "inputs": [{"source_path": source.media_path}]}
    encoded = json.dumps(source.audio_graph, sort_keys=True, ensure_ascii=False).encode()
    source.export_context["project_revision"] = "audio-sha256:" + hashlib.sha256(encoded).hexdigest()
    store = RenderQueueStore(tmp_path / "q.json")
    store.save([QueuedRenderJob(source, status="Rendering")])
    assert store.load()[0].status == "Interrupted"
    source.audio_graph["version"] = 2
    store.save([QueuedRenderJob(source, status="Rendering")])
    assert store.load()[0].status == "Failed"


def test_lease_takeover_can_restart_immutable_video_snapshot(tmp_path, monkeypatch):
    import hashlib
    from twobyteasr.exports.studio_render_queue import RenderSnapshot
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject

    source = job(tmp_path)
    source.export_project_data = SubtitleProject(media=StudioMedia(path=source.media_path)).to_dict()
    frozen = RenderSnapshot(source.export_project_data)
    source.export_context["project_revision"] = "sha256:" + hashlib.sha256(frozen.encoded).hexdigest()
    store = RenderQueueStore(tmp_path / "q.json")
    owner = StudioRenderQueue("ffmpeg", store=store)
    handle = owner.adopt(source, threading.Event())
    observer = StudioRenderQueue("ffmpeg", store=store)
    assert observer.read_only
    owner.stop(cancel_current=True, interrupted=True)
    handle.cancelled()
    observer.refresh_owner()
    try:
        assert not observer.read_only
        row, = observer.summaries()
        assert row["status"] == "Interrupted" and not row["restart_error"]
        monkeypatch.setattr(observer, "_ensure_worker_locked", lambda: None)
        assert observer.retry(handle.id)
        assert observer.summaries()[0]["status"] == "Queued"
        assert observer._jobs[0].job.export_project_data is None
        assert observer._jobs[0]._snapshot == frozen
        assert store.load(recover=False)[0].job.export_project_data == source.export_project_data
    finally:
        observer.stop()


def test_queue_edits_are_atomic_when_checkpoint_fails(tmp_path, monkeypatch):
    store = RenderQueueStore(tmp_path / "q.json")
    owner = StudioRenderQueue("ffmpeg", store=store)
    monkeypatch.setattr(owner, "_ensure_worker_locked", lambda: None)
    queued = owner.enqueue(job(tmp_path))
    def fail(_):
        raise PermissionError("busy")
    try:
        with monkeypatch.context() as patch:
            patch.setattr(store, "save", fail)
            with pytest.raises(PermissionError):
                owner.pause(queued.id)
            assert owner.summaries()[0]["status"] == "Queued"
        assert owner.pause(queued.id)
        monkeypatch.setattr(store, "save", fail)
        for change in (owner.cancel, owner.retry, owner.remove):
            with pytest.raises(PermissionError):
                change(queued.id)
            assert owner.summaries()[0]["status"] == "Paused"
            assert store.load(recover=False)[0].status == "Paused"
    finally:
        owner.stop()


def test_shutdown_timeout_holds_lease_until_late_worker_drains(tmp_path):
    entered, finish = threading.Event(), threading.Event()

    def runner(_ffmpeg, job, *, progress, cancelled):
        entered.set()
        assert finish.wait(3) and cancelled()
        raise InterruptedError()

    store = RenderQueueStore(tmp_path / "q.json")
    owner = StudioRenderQueue("ffmpeg", store=store, runner=runner)
    owner.enqueue(job(tmp_path))
    assert entered.wait(3)
    worker = owner._thread
    try:
        owner.stop(cancel_current=True, interrupted=True, timeout=0)
        observer = StudioRenderQueue("ffmpeg", store=store)
        assert observer.read_only
    finally:
        finish.set()
        worker.join(timeout=3)
    assert not worker.is_alive()
    observer.refresh_owner()
    try:
        assert not observer.read_only
        assert observer.summaries()[0]["status"] == "Interrupted"
    finally:
        observer.stop()
