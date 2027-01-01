"""Host handoff, independent W9/W10/W12 APIs and opt-in DX12 acceptance."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.exports import unified_export
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.playback import native_engine, native_media_runtime as runtime
from twobyteasr.playback.native_controller import NativeController
from twobyteasr.playback.native_plan import encode
from twobyteasr.rendering.caption_fx_compiler import _unit_frames


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def job(tmp_path):
    return RenderJob(
        "original.mp4",
        "",
        str(tmp_path / "result.mp4"),
        settings=RenderSettings(
            encoder="h264_nvenc", quality_mode="cbr", bitrate_kbps=60000, width=3840, height=2160, fps=60
        ),
        export_project_data={"project_id": "test"},
        video_graph={"fps": 60},
    )


def test_off_import_and_missing_runtime_preserve_stable_canvas_and_job(monkeypatch, job):
    class Original:
        pass

    calls = []

    def missing():
        calls.append(1)
        raise ImportError("no extension")

    monkeypatch.setattr(runtime, "extension", missing)
    monkeypatch.delenv(native_engine.SWITCH, raising=False)
    snapshot = deepcopy(job)
    for value in ("0", "", "yes", "01", "true", "auto"):
        monkeypatch.setenv(runtime.SWITCH, value)
        assert native_engine.canvas_type(Original) is Original
        assert unified_export.attempt_runtime("ffmpeg", job) is None
    assert not calls and job == snapshot
    monkeypatch.setenv(runtime.SWITCH, "1")
    assert native_engine.canvas_type(Original) is Original
    assert calls == [1]


def test_preserve_single_owner_before_first_plan_and_after_release(monkeypatch):
    from twobyteasr.playback import native_controller
    from twobyteasr.playback.studio_mpv import ADVANCED_OVERLAY_ID, SEEK_COVER_OVERLAY_ID

    engine = SimpleNamespace(drain_traces=lambda: None, close=lambda: None)
    monkeypatch.setattr(native_controller, "create_engine", lambda: engine)

    class Canvas:
        pass

    canvas = Canvas()
    ctl = NativeController(canvas)
    ctl.start()
    assert ctl.owns_captions
    # A legacy tick arriving between device creation and a plan must not
    # touch QImage, map the raw file, or create an extra texture.
    assert ctl.image_overlay(ADVANCED_OVERLAY_ID, None, None)
    assert ctl.set_raw_overlay(SEEK_COVER_OVERLAY_ID, "missing", x=0, y=0, width=1, height=1, stride=4)
    assert not ctl._overlays and not ctl.caption_uploads
    ctl.close()


def test_visual_bidi_order_keeps_original_times_and_rejects_overlaps(monkeypatch):
    monkeypatch.setenv(runtime.SWITCH, "1")
    plan = dict(
        mode="word_reveal",
        units=[
            dict(char_start=1, char_end=2, start_ms=10, end_ms=15),
            dict(char_start=0, char_end=1, start_ms=30, end_ms=42),
        ],
    )
    original = deepcopy(plan)
    units = _unit_frames(plan, "אב")
    assert [(u["start"], u["frames"][-1][0]) for u in units] == [(0, 30000), (1, 10000)]
    assert plan == original
    plan["units"][1]["char_end"] = 2
    with pytest.raises(ValueError):
        _unit_frames(plan, "אב")


def test_static_keys_avoid_expanding_a_six_hour_clock():
    item = dict(timeline_in_ms=0, timeline_out_ms=21_600_000, effects={}, envelopes=[])
    assert list(runtime._key_times(item, Fraction(60))) == [0]
    item["envelopes"].append(dict(start_ms=1000, end_ms=1500))
    keys = list(runtime._key_times(item, Fraction(60)))
    assert keys == [0, *range(60, 92)]


def test_no_silent_encoder_or_colour_change(job):
    assert not unified_export._runtime_reason(job, job.video_graph)
    for cfg in [
        dict(codec="hevc"),
        dict(encoder="libx264"),
        dict(pixel_format="yuv444p"),
        dict(incremental=True),
        dict(quality_mode="cq", quality=52),
        dict(b_frames=2),
        dict(preset="p7"),
        dict(profile="main"),
    ]:
        candidate = replace(job, settings=replace(job.settings, **cfg))
        assert unified_export._runtime_reason(candidate, job.video_graph)
    for changes in [
        dict(ass_path="external.ass"),
        dict(start_seconds=1),
        dict(export_context=dict(preserve_audio_streams=True)),
        dict(export_context=dict(delivery_mode="lossless")),
    ]:
        assert unified_export._runtime_reason(replace(job, **changes), job.video_graph)


def test_mux_carries_compressed_stream_and_exact_fractional_pts(job, tmp_path):
    cmd = unified_export._mux_command("ffmpeg", job, tmp_path, Fraction(60000, 1001), 1.001, "result.mp4")
    assert cmd[cmd.index("-c:v") + 1] == "copy" and cmd[cmd.index("-f") + 1] == "h264"
    assert "rawvideo" not in cmd and "pipe:0" not in cmd
    assert cmd[cmd.index("-bsf:v") + 1] == "setts=pts=N*1001:dts=N*1001:duration=1001:time_base=1/60000"
    assert cmd[cmd.index("-video_track_timescale") + 1] == "60000"


@pytest.mark.parametrize("cancel", [False, True])
def test_encoder_failure_or_cancel_does_not_publish_or_leak_scratch(job, tmp_path, monkeypatch, cancel):
    from twobyteasr.rendering import advanced_renderer

    monkeypatch.setenv(runtime.SWITCH, "1")
    monkeypatch.setattr(runtime, "artifact_dir", lambda: tmp_path)
    (tmp_path / "tb_media_export.exe").touch()
    job.overwrite_existing = True
    output = Path(job.output_path)
    output.write_bytes(b"previous film")
    graph = deepcopy(job.video_graph)
    monkeypatch.setattr(unified_export, "_runtime_job", lambda *a: ({"video": []}, Fraction(60), 10, 600, {}))

    def fail(cmd, **kw):
        folder = Path(cmd[-1]).parent
        (folder / "video.h264").write_bytes(b"partial")
        (folder / "frames.jsonl").touch()
        if cancel:
            raise InterruptedError("cancel")
        return 1, "simulated device failure"

    monkeypatch.setattr(advanced_renderer, "_run_streaming_process", fail)
    if cancel:
        with pytest.raises(InterruptedError):
            unified_export.attempt_runtime("ffmpeg", job)
        assert "media_runtime" not in job.completion_metadata
    else:
        assert unified_export.attempt_runtime("ffmpeg", job) is None
        assert job.completion_metadata["media_runtime"]["route"] == "legacy"
        assert "device failure" in job.completion_metadata["media_runtime"]["reason"]
    assert output.read_bytes() == b"previous film" and graph == job.video_graph
    assert not list(tmp_path.glob(".media-runtime-*"))
    assert not list(tmp_path.glob("*.partial.mp4"))


def test_timeline_receives_only_current_presented_generation(monkeypatch):
    from twobyteasr.studio.native_timeline_widget import load_canvas

    canvas = load_canvas()
    if canvas is None:
        pytest.skip("optional W9 timeline extension not built")
    owner = runtime.Playback.__new__(runtime.Playback)
    owner.session_id = 7
    timeline = SimpleNamespace(canvas=canvas, project=SimpleNamespace(studio_state={}))
    state = dict(
        playing=True,
        ready=True,
        frame=98,
        pts_us=3300000,
        presented_frame=82,
        presented=9,
        epoch=5,
        presented_epoch=5,
        presented_window=True,
        presented_revision=4,
        plan_epoch=4,
        presented_project=3,
        error="",
    )
    owner.notify_timeline(timeline, state, [60, 1])
    assert tuple(canvas.presentation_state()[1:]) == (98, 3300000, 82, 1367, True)
    state["epoch"] = 6
    owner.notify_timeline(timeline, state, [60, 1])
    assert not canvas.presentation_state()[-1]
    assert not canvas.on_presented_frame([7, 3, 4, 4, 12], 1, None, 1, [60, 1], True)
    state.update(presented_epoch=6, presented=10, presented_frame=0, pts_us=None)
    owner.notify_timeline(timeline, state, [60, 1])
    assert tuple(canvas.presentation_state()[1:]) == (98, None, 0, 0, True)


@pytest.mark.skipif(not os.environ.get("W15_SCENE"), reason="requires frozen Windows 4K60 media and DX12")
def test_real_frame_stack_and_preview_generation(app, monkeypatch):
    from twobyteasr.projects.studio_project import SubtitleProject
    from time import monotonic, sleep

    monkeypatch.setenv(runtime.SWITCH, "1")
    scene = Path(os.environ["W15_SCENE"])
    data = json.loads((scene / "project.json").read_text("utf-8"))
    project = SubtitleProject.from_dict(data)
    edl = runtime.compile_edl(project)
    assert edl["fps"] == [60, 1] and edl["duration_ms"] == 10000
    assert {c["track_id"] for c in edl["audio"]} == {"A1", "A2"}
    player = runtime.Playback("ffmpeg")

    def wait(epoch):
        until = monotonic() + 10
        while monotonic() < until:
            s = player.poll_state()
            assert not s["error"], s
            if s["ready"] and s["presented_epoch"] == epoch:
                return s
            sleep(0.005)
        pytest.fail("presentation timeout")

    try:
        payload = encode(edl)
        wait(player.load_plan(payload))
        for f, levels in [(303, 3), (420, 0), (588, 2), (30, 2)]:
            state = wait(player.seek_ms(f * 1000 / 60))
            assert state["presented_frame"] == f and not state["cpu_uploads"]
            lost, rows = player.drain_traces()
            stamp = rows[-1]["stamp"]
            assert not lost and len(stamp["sources"]) == levels
            assert len(stamp["captions"]) == (2 if levels else 0)
            assert all(x["level"] in ("Z1", "Z2") for x in stamp["sources"])
            assert not rows[-1]["presented"]  # headless surfaces are not window evidence
        stripped = runtime.compile_edl(project, subtitles=False)
        state = wait(player.hot_swap_plan(encode(stripped), 8))
        assert state["presented_revision"] == 8 and state["presented_frame"] == 30
        _, rows = player.drain_traces()
        assert not rows[-1]["caption_drawn"] and not rows[-1]["stamp"]["captions"]
        with pytest.raises(ValueError):
            player.hot_swap_plan(payload, 7)
    finally:
        player.close()
    assert runtime.extension().probe()[-1]


def test_verify_receipt_against_original_request_and_revision(job):
    from twobyteasr.playback.unified_render import Unavailable

    rate = Fraction(60)
    job.export_context.update(project_revision="sha256:fixed")
    identity = unified_export._identity(job, "plan")
    good = dict(
        identity,
        api=1,
        frames=600,
        packets=600,
        video_uploads=0,
        diagnostic_bytes=0,
        diagnostic_readbacks=0,
        compressed_bytes=2900,
        width=3840,
        height=2160,
        fps=[60, 1],
        bitrate=60_000_000,
        rate_control="cbr",
        quality=0,
        max_bitrate=0,
        output_fence=600,
        backend="Dx12",
    )
    unified_export._check_runtime_receipt(good, identity, job, rate, 600, 2900)
    for key, value in (
        ("width", 1280),
        ("bitrate", 1000),
        ("revision", 0),
        ("output_fence", None),
        ("output_fence", "600"),
        ("output_fence", 599),
        ("diagnostic_bytes", 1),
        ("video_uploads", False),
        ("revision_key", "other"),
        ("fps", [30, 1]),
    ):
        with pytest.raises(Unavailable):
            unified_export._check_runtime_receipt({**good, key: value}, identity, job, rate, 600, 2900)
    stream = dict(
        codec_type="video",
        codec_name="h264",
        pix_fmt="yuv420p",
        width=3840,
        height=2160,
        nb_frames="600",
        avg_frame_rate="60",
    )
    unified_export._check_muxed_video({"streams": [stream]}, good, rate, 600)
    for change in (dict(nb_frames="N/A"), dict(avg_frame_rate="0/0"), dict(width=1280)):
        with pytest.raises(Unavailable):
            unified_export._check_muxed_video({"streams": [dict(stream, **change)]}, good, rate, 600)


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("crf", ("cq", 20, 0, 0)),
        ("cq", ("cq", 20, 0, 0)),
        ("cbr", ("cbr", 0, 60000000, 0)),
        ("vbr", ("vbr", 0, 60000000, 80000000)),
        ("limited", ("vbr", 0, 60000000, 80000000)),
        ("target", ("vbr", 0, 60000000, 0)),
    ],
)
def test_rate_control_uses_exact_settings(job, mode, expected):
    options = unified_export._runtime_rate(replace(job.settings, quality_mode=mode, max_bitrate_kbps=80000))
    assert (
        options["rate_control"],
        options["quality"],
        options["bitrate"],
        options["max_bitrate"],
    ) == expected
