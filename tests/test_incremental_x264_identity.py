"""Incremental H.264 may reuse unmodified audio but not old encoder decisions."""
from PySide6.QtWidgets import QApplication

from tests.test_delta_export import decoded, make_job, sample
from twobyteasr.exports import delta_export
from twobyteasr.exports.smart_render import render_studio_job
from twobyteasr.exports.studio_render import run_render_job
from twobyteasr.system.platform_media import ffmpeg_tool


def test_incremental_x264_cache_boundary(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    project, _ = sample(tmp_path)

    def encode(name, incremental=True):
        commands = []
        job = make_job(project, tmp_path / (name + ".mp4"), "B")
        job.settings.incremental = incremental

        def capture(event, data):
            if event == "parallel_video_command":
                commands.append(data["command"])

        render_studio_job(ffmpeg_tool(), job, run_render_job, trace=capture)
        return commands, job.completion_metadata.get("delta", {})

    # Simulate the previous producer in a private cache, then use the real
    # index reader. Use a genuine old-style cache, with no edited checksums.
    with monkeypatch.context() as old:
        old.setattr(delta_export, "_X264_SEGMENT_PARAMS", None)
        previous, _ = encode("legacy")
    fresh, result = encode("stable")
    assert len(previous) == len(fresh) == 3
    assert all("-x264-params" not in cmd for cmd in previous)
    for cmd in fresh:
        assert cmd[cmd.index("-x264-params") + 1] == "cpu-independent=1"
        assert cmd[cmd.index("-crf") + 1] == "19"
        assert cmd[cmd.index("-g") + 1] == "60"
    assert not result["reused"] and result["audio"] == "复用音轨"
    warm, receipt = encode("warm")
    assert not warm and len(receipt["reused"]) == 3
    assert decoded(tmp_path / "stable.mp4") == decoded(tmp_path / "warm.mp4")
    assert decoded(tmp_path / "legacy.mp4")[1] == decoded(tmp_path / "stable.mp4")[1]
    plain, _ = encode("plain", incremental=False)
    assert (tmp_path / "plain.mp4").stat().st_size > 0
    assert all("-x264-params" not in cmd for cmd in plain)
