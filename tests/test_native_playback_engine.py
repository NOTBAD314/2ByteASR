"""Contracts of the opt-in player, without changing existing mpv tests."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from fractions import Fraction

import pytest

from twobyteasr.playback.native_engine import SWITCH, canvas_type, create_engine
from twobyteasr.playback.native_plan import encode, rational_rate

native = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get(SWITCH) != "1",
    reason="requires the opt-in Windows build of native/tb_playback",
)


def test_disabled_factory_does_not_touch_extension(monkeypatch):
    from twobyteasr.playback import native_engine

    def fail():
        raise AssertionError("disabled playback opened a library")

    monkeypatch.setattr(native_engine, "extension", fail)
    for switch in ("", "0", "true", "01"):
        monkeypatch.setenv(SWITCH, switch)
        assert canvas_type(object) is object


def test_missing_extension_keeps_the_player(monkeypatch):
    from twobyteasr.playback import native_engine

    def missing():
        raise ImportError("optional extension missing")

    monkeypatch.setenv(SWITCH, "1")
    monkeypatch.setattr(native_engine, "extension", missing)
    assert canvas_type(object) is object


def test_overlapping_previews_restore_the_previous_caption_mode(monkeypatch):
    from twobyteasr.playback.native_engine import InProcessCaptions

    key = InProcessCaptions.key
    monkeypatch.setenv(key, "1")
    a, b = InProcessCaptions(), InProcessCaptions()
    assert os.environ[key] == "0"
    a.release()
    a.release()
    assert os.environ[key] == "0"
    b.release()
    assert os.environ[key] == "1"


def test_rational_rates_and_vfr():
    assert rational_rate(Fraction(60000, 1001)) == [60000, 1001]
    assert rational_rate(24.0) == [24, 1]
    assert rational_rate(None) == [0, 0]


def test_mask_resources_never_expose_the_unfiltered_picture():
    from types import SimpleNamespace

    from twobyteasr.playback.native_placement import paint

    project = SimpleNamespace(media=SimpleNamespace(width=1920, height=1080))
    clip = SimpleNamespace(effects={"object_masks": [{"use": "cutout", "keys": []}]})
    warnings = set()
    assert paint(project, clip, {}, warnings)["protected"] is True
    assert warnings
    clip.effects = {
        "redactions": [
            {
                "kind": "solid",
                "color": "#FF0000",
                "start_ms": 100,
                "end_ms": 800,
                "keyframes": [{"t": 100, "x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5}],
            }
        ]
    }
    style = paint(project, clip, {}, set())
    assert style["covers"][0]["keys"] == [[100, [0.25, 0.25, 0.75, 0.75]]]
    assert style["covers"][0]["color"] == [1.0, 0.0, 0.0]


@pytest.fixture(scope="module")
def movie(tmp_path_factory):
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path

    path = tmp_path_factory.mktemp("coded") / "sample.mp4"
    subprocess.run(
        [
            str(studio_ffmpeg_path()),
            "-nostdin",
            "-hide_banner",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x180:r=30:d=3",
            "-colorspace",
            "bt709",
            "-c:v",
            "libx264",
            "-bf",
            "2",
            "-g",
            "15",
            "-threads",
            "2",
            str(path),
        ],
        check=True,
        timeout=15,
    )
    return path


@pytest.fixture
def engine():
    instance = create_engine()
    try:
        yield instance
    finally:
        instance.close()


def wait(engine, epoch):
    until = time.monotonic() + 6
    while time.monotonic() < until:
        state = engine.poll_state()
        if state["error"]:
            pytest.fail(repr(state))
        if state["ready"] and state["presented_epoch"] == epoch:
            return state
        time.sleep(0.002)
    pytest.fail(f"timeout awaiting epoch {epoch} {state}")


def clip(path, a=0, b=3000, c=0):
    return {
        "path": str(path),
        "asset_id": "M",
        "track_id": "V1",
        "timeline_in_ms": a,
        "timeline_out_ms": b,
        "source_in_ms": c,
        "source_out_ms": c + b - a,
        "source_fps": [30, 1],
    }


@native
def test_picture_choice_matches_export_on_half_open_edges(movie, engine):
    from twobyteasr.exports import cut_frames

    rows = [clip(movie, 0, 67, 33), clip(movie, 67, 700, 100), clip(movie, 1300, 2700, 500)]
    plan = {"duration_ms": 2700, "fps": [30, 1], "video": rows}
    wait(engine, engine.load_plan(encode(plan)))
    originals = cut_frames.in_slices(rows)
    fps = Fraction(30)
    asset = {"canonical_source": str(movie), "video_metadata": {"fps": 30}}
    for index in (0, 1, 2, 3, 20, 21, 25, 38, 39, 40, 59, 80):
        ms = round(index * 1000 / 30)
        state = wait(engine, engine.seek_ms(ms))
        assert state["presented_frame"] == index
        cue = next(
            (
                c
                for c in originals
                if cut_frames.frame_index(c["timeline_in_ms"], 0, fps)
                <= index
                < cut_frames.frame_index(c["timeline_out_ms"], 0, fps)
            ),
            None,
        )
        if cue is None:
            assert state["pts_us"] is None and state["backend"] == "gap"
            w, h, buf = engine.grab_frame()
            assert buf == bytes((0, 0, 0, 255)) * (w * h)
        else:
            target, guard = cut_frames.snapped_source(cue, asset, index / fps, fps, 1)
            assert abs(state["source_target_us"] - round(target * 1.0e6)) <= 1
            expected = int((target + guard) * fps)
            assert round(state["pts_us"] * 30 / 1.0e6) == expected


@native
def test_hot_swap_reuses_reader_and_preserves_latest_epoch(movie, engine):
    first = encode({"duration_ms": 3000, "video": [clip(movie)]})
    wait(engine, engine.load_plan(first))
    for i in range(25):
        engine.seek_ms(2890 if i % 2 else 2200)
    wait(engine, engine.seek_ms(0))
    changed = encode({"duration_ms": 1500, "video": [clip(movie, 0, 1500, 1000)]})
    state = wait(engine, engine.hot_swap_plan(changed, 53))
    assert state["decoder_opens"] == 1
    assert state["pts_us"] == 1000000
    with pytest.raises(ValueError):
        engine.hot_swap_plan(first, 52)
    with pytest.raises(ValueError):
        engine.hot_swap_plan("not json", 54)
    assert engine.poll_state()["plan_epoch"] == 53
    assert engine.poll_state()["position_ms"] == 0.0


@native
def test_native_reverse_and_cancelled_edit(movie, engine):
    plan = encode({"duration_ms": 3000, "video": [clip(movie)]})
    wait(engine, engine.load_plan(plan))
    wait(engine, engine.seek_ms(2400))
    engine.set_rate(-2.0)
    wait(engine, engine.play())
    end = time.monotonic() + 2
    while time.monotonic() < end and engine.poll_state()["presented_frame"] >= 67:
        time.sleep(0.005)
    assert engine.poll_state()["presented_frame"] < 67
    held = engine.begin_edit()
    assert engine.poll_state()["editing"]
    assert engine.poll_state()["position_ms"] == held
    wait(engine, engine.cancel_edit())
    assert not engine.poll_state()["editing"]
    engine.pause()
    with pytest.raises(ValueError):
        engine.set_rate(0)
    engine.close()
    state = engine.poll_state()
    assert state["closed"] and not state["ready"] and not state["playing"]


@native
def test_workbench_factory_and_project_time_snapshot():
    from twobyteasr.playback.native_controller import NativeClock
    from twobyteasr.studio.studio_video_canvas import MpvCanvas

    assert MpvCanvas.native_playback
    clock = NativeClock()
    for frame in (32, 31, 30):
        s = clock.accept(
            {
                "epoch": 9,
                "presented": 51 - frame,
                "presented_frame": frame,
                "position_ms": frame * 1000 / 30,
                "ready": True,
                "rate": -1.0,
                "playing": True,
                "error": "",
            },
            (30, 1),
            "visual_tick",
        )
        assert s.playback_generation == 9 and s.playback_rate == -1.0
        assert s.presentation_media_ms == pytest.approx(frame * 1000 / 30)
        assert not s.paused and not s.exact_seek_pending
