"""Real FFmpeg and application shutdown, with the player disabled."""
import shutil
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from tests.test_packet_merge import sample
from tests.test_precise_delivery import job_for
from twobyteasr.exports import studio_render_queue as queue
from twobyteasr.exports import studio_render as render
from twobyteasr.rendering.advanced_renderer import _run_streaming_process


def test_encoder_outlives_project_then_stops_with_queue(sample, tmp_path, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_DIAGNOSTIC_NO_PLAYER", "1")
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    page.project = SubtitleProject(StudioMedia(str(sample), duration_ms=6400, width=320, height=180))
    page.project.validate()
    ffmpeg = shutil.which("ffmpeg")
    started = threading.Event()

    def encode(binary, job, progress, cancelled):
        # Pace the first actual H.264/AAC encode so the page can close mid-run.
        first = Path(job.output_path).name == "0.mp4"
        cmd = [binary, "-v", "error", "-progress", "pipe:1", "-nostats",
               *(["-re"] if first else []), "-i", str(sample), "-t", "2" if first else "0.3",
               "-c:v", "libx264", "-c:a", "aac", job.output_path]
        code, tail = _run_streaming_process(
            cmd, cancelled=cancelled,
            on_line=lambda line: started.set() if line.startswith("frame=") else None)
        assert code == 0, tail

    jobs = queue.StudioRenderQueue(ffmpeg, runner=encode, store=queue.RenderQueueStore(tmp_path / "jobs.json"))
    monkeypatch.setattr(queue, "_QUEUE", jobs)
    queue.install_render_shutdown(app)
    try:
        for i in range(3):
            jobs.enqueue(job_for(sample, tmp_path / f"{i}.mp4", [(sample, 0, 6400)]))
        assert started.wait(6)
        assert jobs.jobs()[0].status == "Rendering"
        page._close_project_session("project_hub")
        deadline = time.monotonic() + 10
        while jobs.unfinished_count() and time.monotonic() < deadline:
            time.sleep(.02)
        assert [j.status for j in jobs.jobs()] == ["Completed"] * 3, [j.error for j in jobs.jobs()]
        assert all(Path(j.job.output_path).stat().st_size for j in jobs.jobs())
        monkeypatch.setattr(render, "_capability_cache_path", lambda: tmp_path / "probe.json")
        scan = render.start_encoder_capability_scan(ffmpeg)
        worker = jobs._thread
        assert scan.is_alive() and worker.is_alive()
        QTimer.singleShot(30, app.quit)
        assert app.exec() == 0
        assert not scan.is_alive() and not worker.is_alive()
    finally:
        jobs.stop(cancel_current=True)
        page.close_page()
        page.close()
        page.deleteLater()


def test_live_cancel_and_bad_ffmpeg_exit(tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg required")
    started = threading.Event()
    cmd = [ffmpeg, "-v", "error", "-progress", "pipe:1", "-re", "-f", "lavfi",
           "-i", "testsrc2=s=320x180:d=6", "-c:v", "libx264", "-f", "null", "-"]
    with pytest.raises(InterruptedError):
        _run_streaming_process(cmd, cancelled=started.is_set,
                               on_line=lambda line: started.set() if line.startswith("frame=") else None)
    code, _ = _run_streaming_process([ffmpeg, "-v", "error", "-i", str(tmp_path / "missing.mp4")])
    assert code != 0
    assert not [t for t in threading.enumerate()
                if t.name.startswith(("advanced-render-", "streaming-process-stdin"))]
