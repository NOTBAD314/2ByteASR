"""匯出時疊上去的動畫字幕：每一格都要疊在自己那一刻，不能早一格、晚一格或少第一格。用真的 FFmpeg 疊一次再逐格檢查。

另外：同時開兩路編碼要多用暫存空間、記憶體和顯示卡，資源不夠時必須退回單路，否則會寫滿使用者的硬碟。
"""
import math
import os
import re
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest

from twobyteasr.exports import export_acceleration, parallel_export_policy as policy
from twobyteasr.exports.export_filtergraph import INLINE_GRAPH_LIMIT, overlay_input_args, overlay_timing_filter, script_long_filtergraph
from twobyteasr.exports.studio_render import RenderJob, RenderSettings

BUNDLED = Path(__file__).resolve().parents[1] / "tools/ffmpeg/bin/ffmpeg.exe"
FFMPEG = str(BUNDLED) if BUNDLED.is_file() and os.name == "nt" else shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="需要 ffmpeg")
SIZE, SHOWN = 16, 7


def run(*args):
    return subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", *map(str, args)], check=True, capture_output=True).stdout


@pytest.fixture(scope="module")
def pieces(tmp_path_factory):
    """每種影格率一支 7 格的動畫，第 n 格的亮度是 40+20n。"""
    made = {}

    def make(fps, listed):
        if (fps, listed) not in made:
            folder = tmp_path_factory.mktemp("overlay")
            rate = Fraction(str(fps)).limit_denominator(100100)
            path = folder / "moving.mov"
            run("-f", "lavfi", "-i", f"color=c=black:s={SIZE}x{SIZE}:r={rate},format=gray,geq=lum='40+20*N',format=argb", "-frames:v", SHOWN,
                "-c:v", "qtrle", "-pix_fmt", "argb", "-video_track_timescale", 90000, path)
            if listed:
                (folder / "all.ffconcat").write_text("ffconcat version 1.0\nfile 'moving.mov'\n", "utf-8")
                path = folder / "all.ffconcat"
            made[fps, listed] = path
        return made[fps, listed]
    return make


@needs_ffmpeg
@pytest.mark.parametrize("listed", [False, True], ids=["one file", "merged list"])
@pytest.mark.parametrize("fps", [24000 / 1001, 25, 29.97, 30, 60000 / 1001])
@pytest.mark.parametrize("start", ["frame 0", "frame 1", "frame 13", "frame 31", "0.4 of a frame", "9.7 frames", "1.25 s"])
def test_every_overlay_frame_lands_on_its_own_output_frame(pieces, fps, start, listed):
    path = pieces(fps, listed)
    rate = Fraction(str(fps)).limit_denominator(100100)
    seconds = {"0.4 of a frame": .4 / rate, "9.7 frames": 9.7 / rate, "1.25 s": 1.25}.get(start)
    if seconds is None:
        seconds = int(start.split()[1]) / fps
    total = math.ceil(seconds * fps) + SHOWN + 5
    raw = run("-f", "lavfi", "-i", f"color=c=black:s={SIZE}x{SIZE}:r={rate}", *overlay_input_args(path), "-filter_complex",
              f"[0:v]settb=AVTB,setpts=N/({rate}*TB)[base];[1:v]{overlay_timing_filter(float(seconds), fps, path)}[top];[base][top]overlay=eof_action=pass:format=gbrp[v]",
              "-map", "[v]", "-frames:v", total, "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-")
    shown = [round((raw[n * SIZE * SIZE + SIZE * SIZE // 2] - 40) / 20) if raw[n * SIZE * SIZE + SIZE * SIZE // 2] > 25 else None for n in range(len(raw) // SIZE // SIZE)]
    late = float(seconds) * float(rate)
    first = round(late) if abs(late - round(late)) < 1e-6 else math.ceil(late)
    on_grid = abs(late - round(late)) < 1e-6
    # 匯出一律先把開始時間對到影格；沒對到的只是保險路線，FFmpeg 在那裡會提早一格結束。
    count = SHOWN if on_grid else SHOWN - 1
    assert shown[first:first + count] == [*range(count)], "第一格最容易掉"
    assert all(v is None for v in shown[:first] + shown[first + SHOWN:]) and len(shown) == total


@needs_ffmpeg
def test_a_very_long_graph_is_run_from_a_file_with_the_same_picture(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    folder = tmp_path / "2ByteASR-filtergraphs"
    folder.mkdir()
    old, fresh = folder / "old.ffgraph", folder / "fresh.ffgraph"
    for path, age in ((old, 3 * 86400), (fresh, 3600)):
        path.write_text("x"), os.utime(path, (path.stat().st_mtime - age,) * 2)
    graph = "[0:v]" + ",".join(["negate"] * (INLINE_GRAPH_LIMIT // 7 + 40)) + "[v]"
    command = ["-f", "lavfi", "-i", "color=c=red:s=16x16", "-filter_complex", graph, "-map", "[v]", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    moved = script_long_filtergraph(command)
    assert len(graph) > INLINE_GRAPH_LIMIT and max(map(len, moved)) < 1000 and moved[-8:] == command[-8:] and moved[:4] == command[:4]
    assert Path(moved[moved.index("-/filter_complex") + 1]).read_text("utf-8") == graph
    version = re.match(r"ffmpeg version n?(\d+)", run("-version").decode("utf-8", "replace"))
    if version is None or int(version[1]) >= 7:  # 產品附的是 9；第 7 版起才有這種寫法
        assert run(*moved) == run(*command)
    assert not old.exists() and fresh.exists(), "只清掉兩天前的"
    short = ["-i", "a", "-filter_complex", "x" * INLINE_GRAPH_LIMIT, "b"]
    assert script_long_filtergraph(short) == short and script_long_filtergraph(["-i", "a"]) == ["-i", "a"]


# ---------------------------------------------------------------- 兩路編碼的資源

GIB = 1024 ** 3


@pytest.fixture
def machine(monkeypatch, tmp_path):
    """一台有 NVIDIA 顯示卡的電腦；每個測試只改其中一項。"""
    state = SimpleNamespace(memory=32 * GIB, disk=500 * GIB, cpu=10, history={}, device=dict(device="card", driver="1", free_vram_bytes=8 * GIB, encoder_percent=0, decoder_percent=0, gpu_percent=5))
    (tmp_path / "ffmpeg.exe").write_bytes(b"x"), (tmp_path / "film.mp4").write_bytes(b"x")
    monkeypatch.setattr(policy.shutil, "disk_usage", lambda path: SimpleNamespace(free=state.disk))
    monkeypatch.setattr("psutil.virtual_memory", lambda: SimpleNamespace(available=state.memory))
    monkeypatch.setattr("psutil.cpu_percent", lambda interval=None: state.cpu)
    monkeypatch.setattr(export_acceleration, "device_observation", lambda: dict(state.device))
    monkeypatch.setattr(export_acceleration, "read_history", lambda key: state.history)

    def decide(segments="auto", seconds=3600., **settings):
        job = RenderJob(str(tmp_path / "film.mp4"), "", str(tmp_path / "not made yet" / "out.mp4"),
                        RenderSettings(**dict(dict(encoder="h264_nvenc", width=3840, height=2160, fps=60., quality=20), **settings)), duration_seconds=seconds)
        job.export_context["parallel_segments"] = segments
        state.job = job
        return policy.parallel_decision(job, str(tmp_path / "ffmpeg.exe"))
    state.decide = decide
    return state


def test_a_long_4k_export_on_an_idle_computer_uses_two(machine):
    assert machine.decide()["segments"] == machine.decide("2")["segments"] == 2 and machine.decide("1")["segments"] == 1


@pytest.mark.parametrize("wanted", ["auto", "2"])
def test_two_segments_and_the_finished_file_must_fit_on_the_disk(machine, wanted):
    machine.decide(wanted, seconds=1200., quality_mode="vbr", bitrate_kbps=20_000, max_bitrate_kbps=40_000, audio_bitrate_kbps=320)
    needed = policy.temporary_space_estimate(machine.job)["required_bytes"]
    video, sound = 40_000_000 * 1200 / 8, 320_000 * 1200 / 8
    assert needed >= 2 * (video + sound) + 2 * sound, "最多會同時存在兩份畫面、聲音和中間的聲音檔"
    for free, segments in ((needed, 2), (needed - 1, 1)):
        machine.disk = free
        found = machine.decide(wanted, seconds=1200., quality_mode="vbr", bitrate_kbps=20_000, max_bitrate_kbps=40_000, audio_bitrate_kbps=320)
        assert found["segments"] == segments and ("cannot hold" in found["reason"]) is (segments == 1)


def test_the_space_needed_grows_with_the_work(machine):
    def needed(**changes):
        machine.decide(**changes)
        return policy.temporary_space_estimate(machine.job)
    base = needed()
    assert needed(seconds=7200.)["video_bytes"] == pytest.approx(2 * base["video_bytes"], rel=1e-6) and needed(fps=30.)["video_bytes"] == pytest.approx(base["video_bytes"] / 2, rel=1e-6)
    assert needed(quality=14)["video_bytes"] == pytest.approx(2 * base["video_bytes"], rel=1e-6) and needed(quality=35)["video_bytes"] == base["video_bytes"], "畫質調低時不能少估"
    assert needed(width=640, height=360, fps=24.)["video_bytes"] == 8_000_000 * 3600 // 8, "小畫面也至少算 8 Mbps"
    assert needed(width=0, height=0)["video_bytes"] == needed(width=1920, height=1080)["video_bytes"]
    assert needed(seconds=599.)["source_audio_bytes"] == 0 < needed(seconds=600.)["source_audio_bytes"]
    assert base["required_memory_bytes"] == 3 * GIB and needed(width=7680, height=4320)["required_memory_bytes"] == 7680 * 4320 * 8 * 32


@pytest.mark.parametrize("wanted", ["auto", "2"])
def test_memory_must_be_enough(machine, wanted):
    for free, segments in ((3 * GIB, 2), (3 * GIB - 1, 1)):
        machine.memory = free
        assert machine.decide(wanted)["segments"] == segments


@pytest.mark.parametrize("name,ok,busy", [("encoder_percent", 74, 75), ("decoder_percent", 84, 85), ("gpu_percent", 89, 90), ("cpu", 89, 90)])
def test_a_busy_computer_is_left_alone(machine, name, ok, busy):
    for load, segments in ((ok, 2), (busy, 1)):
        machine.device.update({name: load}) if name != "cpu" else setattr(machine, "cpu", load)
        assert machine.decide()["segments"] == segments


def test_card_memory_failures_and_short_films_stay_single(machine):
    need = 3840 * 2160 * 256
    for free, segments in ((need, 2), (need - 1, 1)):
        machine.device["free_vram_bytes"] = free
        assert machine.decide()["segments"] == segments
    machine.device["free_vram_bytes"] = 8 * GIB
    assert machine.decide(seconds=59.)["segments"] == 1 and machine.decide("2", seconds=59.)["segments"] == 2
    machine.history = dict(session_failure_until=4e9)
    assert machine.decide()["segments"] == 1 and "failure" in machine.decide()["reason"]
    machine.history = dict(session_failure_until=1.)
    assert machine.decide()["segments"] == 2
    machine.device = dict(unavailable=True)
    assert machine.decide()["segments"] == 1


def test_measured_times_replace_the_guess(machine):
    for two, segments in (([60., 61., 59.], 2), ([99.5, 99.5], 1), ([140.], 1)):
        machine.history = dict(samples={"1": [100., 101., 99.], "2": two})
        assert machine.decide()["segments"] == segments
    machine.history = dict(samples={"2": [1.]})
    assert machine.decide()["cost_source"].startswith("conservative"), "只有其中一種量過就不能比"


@pytest.mark.parametrize("change", [dict(encoder="libx264"), dict(encoder="h264_qsv"), dict(container="flv"), dict(fps=0.), dict(seconds=0.), dict(seconds=None)])
def test_only_checked_kinds_of_export_are_split(machine, change):
    assert machine.decide("2", **change)["segments"] == 1
