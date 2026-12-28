"""匯出：只使用這台電腦真的能用的編碼器；背景佇列每一筆的狀態、重試與完成通知都要對。"""
import json
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

from twobyteasr.exports import studio_render as render
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue


class Computer:
    """一台電腦：這份 FFmpeg 列出哪些編碼器、實際上哪些能用。"""

    def __init__(self, listed, working):
        self.listed, self.working, self.tried, self.broken, self.slow, self.on_command = list(listed), set(working), [], False, set(), None

    def __call__(self, command, **_options):
        command = [str(part) for part in command]
        if self.on_command:
            self.on_command(command)
        answer = lambda code=0, out="", err="": SimpleNamespace(returncode=code, stdout=out, stderr=err)
        if command[0] == "nvidia-smi":
            raise OSError("no such program")
        if self.broken:
            return answer(1, err="cannot start")
        if "-version" in command:
            return answer(out="ffmpeg version 9.0\nbuilt with gcc")
        if "-muxers" in command:
            return answer(out="File formats:\n D. = Demuxing supported\n .E = Muxing supported\n --\n  E mp4   MP4\n")
        if "-hwaccels" in command:
            return answer(out="Hardware acceleration methods:\ncuda\n\nqsv\n")
        if "-encoders" in command:
            return answer(out="Encoders:\n V..... = Video\n" + "".join(f" V....D {name}  text\n" for name in self.listed) + " A....D aac  AAC\n")
        name = command[command.index("-c:v") + 1]
        self.tried.append(name)
        if name in self.slow:
            raise subprocess.TimeoutExpired(command, 20)
        return answer() if name in self.working else answer(1, err=f"{name}: no capable devices found")


@pytest.fixture
def computer(tmp_path, monkeypatch):
    binary = tmp_path / "ffmpeg.exe"
    binary.write_bytes(b"one")
    monkeypatch.setattr(render, "_capability_cache_path", lambda: tmp_path / "cache" / "encoders.json")
    monkeypatch.setattr(render, "_encoder_devices", lambda: ["card"])
    render.available_encoders.cache_clear(), render.probe_encoder.cache_clear()

    def make(listed, working):
        found = Computer(listed, working)
        monkeypatch.setattr(render, "run_hidden_subprocess", found)
        found.path, found.cache = binary, tmp_path / "cache" / "encoders.json"
        return found
    yield make
    render.available_encoders.cache_clear(), render.probe_encoder.cache_clear()


ALL = [name for names in render.VIDEO_ENCODERS.values() for name in names]


def test_the_scan_offers_only_what_really_works(computer):
    pc = computer([n for n in ALL if n != "hevc_qsv"], {"h264_qsv", "hevc_qsv", "libx264"})
    pc.slow = {"h264_amf"}
    found = render.scan_encoder_capabilities(pc.path)
    assert found["available_by_codec"] == dict(h264=["h264_qsv", "libx264"], hevc=["libx265"], av1=["libsvtav1", "libaom-av1"])
    assert "hevc_qsv" not in pc.tried and found["probe_failures"]["hevc_qsv"] == "not listed by this FFmpeg build"
    assert found["probe_failures"]["h264_nvenc"] == "h264_nvenc: no capable devices found" and "timeout" in found["probe_failures"]["h264_amf"]
    assert (found["ffmpeg_version"], found["audio_encoders"], found["hwaccels"]) == ("ffmpeg version 9.0", ["aac"], ["cuda", "qsv"])
    assert json.loads(pc.cache.read_text("utf-8")) == found == render.load_encoder_capabilities(pc.path)


@pytest.mark.parametrize("scanned", [True, False])
@pytest.mark.parametrize("wanted,codec,chosen", [("auto", "h264", "h264_qsv"), ("auto", "hevc", "libx265"), ("libx264", "h264", "libx264"), ("h264_qsv", "h264", "h264_qsv"),
                                                 ("h264_nvenc", "h264", None), ("h264_amf", "h264", None), ("libx264", "hevc", None)])
def test_the_chosen_encoder_works_or_the_user_is_told(computer, scanned, wanted, codec, chosen):
    pc = computer([n for n in ALL if n != "h264_amf"], {"h264_qsv", "h264_amf", "libx264", "libx265"})
    if scanned:
        render.scan_encoder_capabilities(pc.path)
        pc.tried.clear()
    settings = RenderSettings(codec=codec, encoder=wanted)
    if chosen is None:
        with pytest.raises(RuntimeError, match=wanted):
            render.select_encoder(pc.path, settings)
    else:
        assert render.select_encoder(pc.path, settings) == chosen
    if scanned:
        assert pc.tried == [], "掃描過就不再碰顯示卡"
    elif wanted != "auto":
        assert set(pc.tried) <= {wanted}, "指定了一種就只試那一種"


def test_no_encoder_at_all_is_an_error(computer):
    pc = computer(["h264_nvenc"], set())
    with pytest.raises(RuntimeError, match="h264"):
        render.select_encoder(pc.path, RenderSettings())


def test_a_changed_ffmpeg_is_scanned_again(computer):
    pc = computer(ALL, {"h264_qsv"})
    render.scan_encoder_capabilities(pc.path)
    pc.path.write_bytes(b"another build")
    assert render.load_encoder_capabilities(pc.path) is None


def test_a_broken_ffmpeg_leaves_no_result_behind(computer):
    pc = computer(ALL, {"h264_qsv"})
    pc.broken = True
    with pytest.raises(RuntimeError, match="cannot start"):
        render.scan_encoder_capabilities(pc.path)
    with pytest.raises(RuntimeError, match="cannot start"):
        render.available_encoders(str(pc.path))
    assert not pc.cache.exists()
    pc.broken = False
    assert render.scan_encoder_capabilities(pc.path)["available_by_codec"]["h264"][0] == "h264_qsv"


def test_cancelling_at_any_moment_stops_and_saves_nothing(computer):
    pc = computer(ALL, {"h264_qsv", "libx264"})
    commands = []
    pc.on_command = commands.append
    render.scan_encoder_capabilities(pc.path)
    total = len(commands)
    pc.cache.unlink()
    for stop_after in range(total):
        render.available_encoders.cache_clear()
        commands.clear()
        with pytest.raises(InterruptedError):
            render.scan_encoder_capabilities(pc.path, cancelled=lambda: len(commands) > stop_after)
        assert len(commands) == stop_after + 1, "取消後不再開新的程式"
        assert not pc.cache.exists()


def test_a_probe_with_the_real_settings_uses_them(computer):
    pc = computer(ALL, {"libx264"})
    commands = []
    pc.on_command = commands.append
    found = render.probe_encoder_detail(str(pc.path), "libx264", settings=RenderSettings(width=3840, height=2160, fps=59.94, profile="high", level="5.2", pixel_format="yuv420p"))
    text = " ".join(commands[-1])
    assert found["functional"] is True and found["frame_size"] == "3840x2160" and found["returncode"] == 0 and found["encoder"] == "libx264"
    assert "s=3840x2160:r=59.94" in text and "-profile:v high" in text and "-level:v 5.2" in text and "-pix_fmt yuv420p" in text
    commands.clear()
    found = render.probe_encoder_detail(str(pc.path), "h264_nvenc", settings=RenderSettings())
    assert found["functional"] is False and found["returncode"] == 1 and "no capable devices" in found["stderr"]
    assert f"s={render.PROBE_FRAME_SIZE}:r=24" in " ".join(commands[-1])
    commands.clear()
    assert render.probe_encoder_detail(str(pc.path), "h264_mf")["pixel_format"] == "nv12" and "-hw_encoding 1" in " ".join(commands[-1])


def test_every_open_page_hears_the_one_shared_scan(computer):
    pc = computer(ALL, {"h264_qsv"})
    gate, heard = threading.Event(), []
    pc.on_command = lambda command: gate.wait(10)

    def closed(_result):
        raise RuntimeError("Internal C++ object already deleted")
    first = render.start_encoder_capability_scan(pc.path, on_ready=closed)
    second = render.start_encoder_capability_scan(pc.path, on_ready=heard.append)
    third = render.start_encoder_capability_scan(pc.path)
    assert first is second is third
    gate.set()
    first.join(20)
    assert len(heard) == 1 and heard[0]["available_by_codec"]["h264"][0] == "h264_qsv", "一頁關掉了，別頁還是要收到"
    assert render.start_encoder_capability_scan(pc.path, on_ready=heard.append) is None and heard[1] == heard[0]


def test_a_cancelled_scan_tells_nobody_and_can_be_started_again(computer):
    pc = computer(ALL, {"h264_qsv"})
    stop, heard = threading.Event(), []
    pc.on_command = lambda command: stop.set()
    first = render.start_encoder_capability_scan(pc.path, cancel_event=stop, on_ready=heard.append)
    first.join(20)
    assert heard == [] and not pc.cache.exists()
    pc.on_command = None
    again = render.start_encoder_capability_scan(pc.path, on_ready=heard.append)
    assert again is not None and again is not first
    again.join(20)
    assert len(heard) == 1


# ---------------------------------------------------------------- 佇列


def job(tmp_path, name, **settings):
    return RenderJob(str(tmp_path / "source.mp4"), str(tmp_path / "subtitles.ass"), str(tmp_path / name), RenderSettings(**dict(dict(encoder="libx264"), **settings)),
                     start_seconds=0.0, duration_seconds=10.0)


def until(check, seconds=8):
    end = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < end, "等太久"
        time.sleep(.005)


@pytest.fixture
def queue(tmp_path):
    made = []

    def make(runner=lambda *a, **k: None):
        made.append(StudioRenderQueue(tmp_path / "ffmpeg.exe", store=RenderQueueStore(tmp_path / "q.json"), runner=runner))
        return made[-1]
    yield make
    for one in made:
        one.stop(cancel_current=True)


def rows(queue):
    return {row["output_path"].replace("\\", "/").rsplit("/", 1)[-1]: row for row in queue.summaries()}


def test_places_in_line_count_only_unfinished_work(queue, tmp_path):
    gate = threading.Event()
    line = queue(lambda *a, **k: gate.wait(10))
    assert line.running is False
    first, second, third = (line.enqueue(job(tmp_path, f"{n}.mp4")) for n in "abc")
    until(lambda: rows(line)["a.mp4"]["status"] == "Rendering")
    assert line.running is True and [line.position(j.id) for j in (first, second, third)] == [1, 2, 3] and line.position("nobody") == 0
    assert rows(line)["a.mp4"]["elapsed_seconds"] is not None and rows(line)["b.mp4"]["elapsed_seconds"] is None
    assert line.cancel(second.id) and [line.position(j.id) for j in (first, second, third)] == [1, 0, 2] and line.unfinished_count() == 2
    assert not line.cancel(second.id) and not line.cancel("nobody") and not line.retry(first.id) and not line.remove(first.id)
    gate.set()
    until(lambda: line.unfinished_count() == 0)
    assert [line.position(j.id) for j in (first, second, third)] == [0, 0, 0]
    assert [r["status"] for r in line.summaries()] == ["Completed", "Cancelled", "Completed"] and all(r["elapsed_seconds"] is None for r in line.summaries())


def test_a_handed_over_export_reports_its_end_once(queue, tmp_path):
    line, done = queue(), []
    handle = line.adopt(job(tmp_path, "front.mp4"), threading.Event(), on_success=lambda: done.append("front"))
    assert rows(line)["front.mp4"]["adopted"] is True and rows(line)["front.mp4"]["elapsed_seconds"] is not None
    handle.failed("disk full")
    after = rows(line)["front.mp4"]
    assert (after["status"], after["error"], after["adopted"], after["elapsed_seconds"], done) == ("Failed", "disk full", False, None, [])
    handle.progress(dict(stage="encode", percent="99"))
    assert rows(line)["front.mp4"]["percent"] == 0, "結束後遲到的進度不算"
    assert line.retry(handle.id)
    until(lambda: rows(line)["front.mp4"]["status"] == "Completed")
    assert done == [], "失敗的那次交代的事，不能在重試成功後又做一次"
    second = line.adopt(job(tmp_path, "second.mp4"), threading.Event(), on_success=lambda: done.append("second"))
    second.succeeded()
    second.succeeded()
    assert done == ["second"] and rows(line)["second.mp4"]["percent"] == 100 and rows(line)["second.mp4"]["elapsed_seconds"] is None


def test_a_retry_forgets_the_old_failure_and_leaves_the_broken_card(queue, tmp_path, monkeypatch):
    used = []

    def runner(ffmpeg, work, **_more):
        used.append(work.settings.encoder)
        if work.settings.encoder == "h264_nvenc":
            work.export_context["failure"] = dict(encoder="h264_nvenc", retry_cpu=True)
            raise RuntimeError("the card stopped answering")
    line = queue(runner)
    one = line.enqueue(job(tmp_path, "a.mp4", encoder="h264_nvenc"))
    until(lambda: rows(line)["a.mp4"]["status"] == "Failed")
    assert rows(line)["a.mp4"]["retry_cpu"] is True and rows(line)["a.mp4"]["error"] == "the card stopped answering"
    assert line.retry(one.id)
    until(lambda: rows(line)["a.mp4"]["status"] == "Completed")
    assert used == ["h264_nvenc", "libx264"] and rows(line)["a.mp4"]["error"] == ""
    assert "failure" not in line.jobs()[0].job.export_context and line.jobs()[0].job.settings.codec == "h264"


def test_a_retry_with_the_same_encoder_also_forgets_the_old_failure(queue, tmp_path):
    line = queue()
    context = dict(failure=dict(encoder="libx264", retry_cpu=False), purpose="web")
    front = job(tmp_path, "a.mp4")
    front.export_context = context
    handle = line.adopt(front, threading.Event())
    handle.failed("disk full")
    assert line.jobs()[0].job.export_context["failure"]["encoder"] == "libx264"
    assert line.retry(handle.id)
    until(lambda: rows(line)["a.mp4"]["status"] == "Completed")
    assert line.jobs()[0].job.export_context.get("purpose") == "web" and "failure" not in line.jobs()[0].job.export_context


def test_the_saved_list_matches_what_is_shown_at_the_end(queue, tmp_path):
    line = queue(lambda ffmpeg, work, progress, cancelled: [progress(dict(stage="encode", percent=str(p))) for p in range(0, 101, 5)])
    for n in "abc":
        line.enqueue(job(tmp_path, f"{n}.mp4"))
    until(lambda: line.unfinished_count() == 0 and [i.status for i in line.store.load()] == ["Completed"] * 3)
    assert [i.progress["overall_percent"] for i in line.store.load()] == ["100"] * 3
    line.stop()
    again = queue()
    assert [(r["id"], r["status"], r["percent"]) for r in again.summaries()] == [(r["id"], r["status"], r["percent"]) for r in line.summaries()]
