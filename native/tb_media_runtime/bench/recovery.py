"""Fail a real encoder after eight submissions. Keep the preview alive.

python native/tb_media_runtime/bench/recovery.py SCENE NEW_OUT .../examples/device_failure.exe
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
import time
from unittest.mock import patch
from scene_media import run, save

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


def main(scene, out, example):
    if "tmp" not in out.parts or not __debug__:
        raise SystemExit("Use an isolated directory below tmp with assertions enabled")
    out.mkdir(exist_ok=False, parents=True)
    os.environ.update(
        TWOBYTEASR_TEST_ROOT=str(out / "local"), TWOBYTEASR_MEDIA_RUNTIME="1", QT_QPA_PLATFORM="offscreen"
    )
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    from twobyteasr.playback import native_media_runtime as runtime
    from twobyteasr.playback.native_plan import encode
    from twobyteasr.projects.studio_project import SubtitleProject, PROJECT_SCHEMA_VERSION
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.exports.unified_export import attempt_runtime
    from twobyteasr.system.platform_media import ffmpeg_tool
    import psutil

    full = SubtitleProject.from_dict(json.loads((scene / "project.json").read_text("utf-8")))
    player = runtime.Playback("ffmpeg")

    def seek(n):
        epoch = player.seek_ms(n * 1000 / 60)
        limit = time.perf_counter() + 9
        while time.perf_counter() < limit:
            state = player.poll_state()
            assert not state["error"], state["error"]
            if state["ready"] and state["presented_epoch"] == epoch:
                assert state["presented_frame"] == n and state["cpu_uploads"] == 0
                lost, batch = player.drain_traces()
                assert not lost and batch[-1]["stamp"]["frame"] == n
                return batch[-1]
            time.sleep(0.005)
        raise RuntimeError("preview failed while export was retiring")

    def children():
        return {(p.pid, p.create_time()) for p in psutil.Process().children(recursive=True) if p.is_running()}

    def no_scratch():
        return not list(out.glob(".media-runtime-*")) and not list(out.glob("*.partial.mp4"))

    source = str(scene / "h264.mp4")
    clip = dict(
        id="on",
        asset_id="h264",
        timeline_in_ms=0,
        timeline_out_ms=1000,
        source_in_ms=0,
        source_out_ms=1000,
        playback_rate=1.0,
        audio_enabled=False,
    )
    simple = SubtitleProject.from_dict(
        dict(
            schema_version=PROJECT_SCHEMA_VERSION,
            project_id="w15-recovery",
            media=dict(path=source, width=3840, height=2160, duration_ms=12000),
            media_pool=[
                dict(
                    asset_id="h264",
                    canonical_source=source,
                    duration_ms=12000,
                    video_metadata=dict(width=3840, height=2160, fps=60, has_video=True),
                )
            ],
            cues=[],
            video_tracks=[dict(id="V1", name="V1", clips=[clip])],
            audio_tracks=[],
            render_settings=dict(fps=60, width=3840, height=2160, _cue_domain="timeline"),
            edit_sequence=dict(
                version=1,
                source_path=source,
                source_duration_ms=12000,
                video_track_locked=False,
                segments=[dict(clip, source_path=source)],
            ),
            studio_state=dict(primary_video_track_id="V1"),
        )
    )
    settings = RenderSettings(
        width=3840,
        height=2160,
        fps=60,
        quality_mode="cbr",
        bitrate_kbps=60000,
        max_bitrate_kbps=60000,
        preset="p4",
        encoder="h264_nvenc",
        audio_codec="none",
    )
    ffmpeg = ffmpeg_tool()

    def request(p, name, duration):
        return RenderJob(
            source,
            "",
            str(out / name),
            settings,
            video_graph=capture_video_graph(p),
            export_project_data=p.to_dict(),
            duration_seconds=duration,
            export_context=dict(delivery_mode="full", expected_output_audio=False),
        )

    record = {}
    try:
        player.load_plan(encode(runtime.compile_edl(full)))
        record["before"] = seek(150)
        initial = children()
        # A test example linked to the real export loop is the sole substitution.
        # No production executable, manifest switch or device is modified.
        probe = out / "example"
        probe.mkdir()
        shutil.copyfile(example, probe / "tb_media_export.exe")
        job = request(simple, "fallback.mp4", 1)
        with patch.object(runtime, "artifact_dir", return_value=probe):
            film = run_render_job(ffmpeg, job)
        record["fallback"] = job.completion_metadata["media_runtime"]
        assert "export device at frame 8" in record["fallback"]["reason"], record["fallback"]
        assert record["fallback"]["route"] == "legacy" and film.exists()
        parsed = json.loads(
            run(
                [
                    ffmpeg.with_name("ffprobe.exe"),
                    "-v",
                    "error",
                    "-count_frames",
                    "-select_streams",
                    "v",
                    "-show_entries",
                    "stream=nb_read_frames,width,height,avg_frame_rate",
                    "-of",
                    "json",
                    film,
                ],
                40,
            )
        )
        stream = parsed["streams"][0]
        assert (stream["width"], stream["height"], stream["nb_read_frames"], stream["avg_frame_rate"]) == (
            3840,
            2160,
            "60",
            "60/1",
        )
        record["recovered"] = stream
        record["survived"] = seek(300)
        assert record["before"]["session"] == record["survived"]["session"] and no_scratch()
        cancelled = request(full, "reserved.mp4", 10)
        cancelled.overwrite_existing = True
        old = Path(cancelled.output_path)
        old.write_bytes(b"previous film")
        positive = []

        def progress(event):
            if event.get("stage") == "encode" and int(event.get("frame", 0)) > 15:
                positive.append(event)

        try:
            attempt_runtime(ffmpeg, cancelled, progress=progress, cancelled=lambda: bool(positive))
        except InterruptedError:
            pass
        else:
            raise AssertionError("cancellation was not propagated")
        assert positive and old.read_bytes() == b"previous film" and no_scratch()
        assert not cancelled.completion_metadata.get("published_monotonic")
        record["cancelled_at"] = positive[0]
        record["resumed"] = seek(120)
        assert record["resumed"]["session"] == record["before"]["session"]
        record["remaining"] = len(children() - initial)
        # A seam seek can legitimately open a second preview HEVC decoder.
    finally:
        player.close()
        deadline = time.perf_counter() + 3
        while children() and time.perf_counter() < deadline:
            time.sleep(0.05)
        record["children_after_close"] = list(children())
        save(out / "result.json", record)
    assert not record["children_after_close"]
    print("complete 60-frame fallback, preview isolation, cancellation and cleanup passed")


if __name__ == "__main__":
    main(*[Path(s).resolve() for s in sys.argv[1:]])
