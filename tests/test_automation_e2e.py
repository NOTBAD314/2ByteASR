"""Offline four-clip acceptance through the public CLI and its real process tree."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

import psutil

from tests.automation_fixtures import movie, offline_env
from twobyteasr.automation.profile import AutomationProfile
from twobyteasr.automation.report import launcher
from twobyteasr.automation.cli import CANCELLED
from twobyteasr.projects.studio_project import load_project
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import popen_hidden_subprocess, stop_process_tree, run_hidden_subprocess


def _tree_run(work, label, args, *, interrupt=False):
    events, error = work / f"{label}.jsonl", work / f"{label}.log"
    observed = {}
    with events.open("wb") as output, error.open("wb") as log:
        process = popen_hidden_subprocess(
            [*launcher(), "--batch", "--json-events", "--control-stdin", *map(str, args)],
            purpose="batch acceptance", own_process_tree=True, env=offline_env(work / "fixture"),
            stdin=subprocess.PIPE, stdout=output, stderr=log)
        try:
            root = psutil.Process(process.pid)
            deadline = time.monotonic() + 150
            signalled = False
            while process.poll() is None:
                if time.monotonic() > deadline:
                    raise TimeoutError(events.read_text("utf8")[-1200:])
                try:
                    for child in root.children(recursive=True):
                        observed[child.pid] = child
                except psutil.NoSuchProcess:
                    pass
                calls = work / "fixture" / "calls.jsonl"
                if interrupt and not signalled and calls.exists() and '"ep3"' in calls.read_text("utf8"):
                    process.stdin.write(b"cancel\n")
                    process.stdin.flush()
                    signalled = True
                time.sleep(.05)
            result = process.wait(timeout=5)
            assert result == (CANCELLED if interrupt else 0), (events.read_text("utf8")[-1500:], error.read_text("utf8")[-500:])
        finally:
            if process.poll() is None:
                stop_process_tree(process)
            process.stdin.close()
    _, alive = psutil.wait_procs(list(observed.values()), timeout=4)
    assert observed and not alive, alive
    lines = [json.loads(s) for s in events.read_text("utf8").splitlines()]
    assert lines[0]["event"] == "queue" and lines[-1]["event"] == "report"
    report_file = Path(lines[-1]["path"])
    report = json.loads(report_file.read_text("utf8"))
    (work / f"{label}-report.json").write_bytes(report_file.read_bytes())
    (work / f"{label}-report.md").write_bytes(report_file.with_suffix(".md").read_bytes())
    assert report["counts"] == lines[-1]["counts"]
    return report, dict(exit_code=result, observed_pids=sorted(observed), alive=[])


def test_four_movies_real_worker_cancel_resume():
    work = Path(os.environ["TWOBYTEASR_TEST_ROOT"]) / "w6-e2e"
    assert "tmp" in work.parts and not work.exists()
    work.mkdir()
    inputs = [movie(work / "inputs" / f"ep{i}.mp4", i) for i in range(1, 5)]
    before = [hashlib.sha256(path.read_bytes()).hexdigest() for path in inputs]
    profile = AutomationProfile(name="连载", exports=("srt", "ass", "jianying", "video"),
                                render_preset="fast").save(work / "show.json")
    fixture = work / "fixture"
    fixture.mkdir()
    (fixture / "fail-ep2").touch()
    (fixture / "hold-ep3").touch()
    first, stopped = _tree_run(work, "cancel", ["--input", work / "inputs", "--profile", profile,
                                 "--output-dir", work / "output", "--max-cost-usd", 0], interrupt=True)
    assert [row["state"] for row in first["items"]] == ["done", "failed", "pending", "pending"]
    assert "离线注入" in first["items"][1]["error"]
    assert "--only 2" in first["items"][1]["retry_command"]
    untouched = {path: Path(path).stat().st_mtime_ns for path in first["items"][0]["outputs"].values()}
    (fixture / "fail-ep2").unlink()
    (fixture / "hold-ep3").unlink()
    final, completed = _tree_run(work, "resume", ["--resume", first["queue_id"]])
    calls = [json.loads(s) for s in (fixture / "calls.jsonl").read_text("utf8").splitlines()]
    assert [row["name"] for row in calls] == ["ep1", "ep2", "ep3", "ep2", "ep3", "ep4"]
    assert all(not psutil.pid_exists(row["pid"]) for row in calls)
    assert final["counts"]["done"] == 4 and not final["cancelled"]
    assert all(Path(p).stat().st_mtime_ns == stamp for p, stamp in untouched.items())
    assert [hashlib.sha256(path.read_bytes()).hexdigest() for path in inputs] == before
    evidence = []
    for row in final["items"]:
        assert row["engine"] == "mock-offline" and row["fallbacks"]
        assert row["cue_count"] == 2 and row["low_confidence"] == 1
        files = {k: Path(p) for k, p in row["outputs"].items()}
        assert len(files) == 5 and all(p.is_file() and p.stat().st_size for p in files.values())
        assert Path(load_project(files["project"]).media.path) == Path(row["source"])
        for kind in ("srt", "ass"):
            content = files[kind].read_text("utf-8-sig")
            assert "开始录制" in content and "下一集再见" in content
        draft = json.loads(files["jianying"].read_text("utf8"))
        meta = json.loads(files["jianying"].with_name("draft_meta_info.json").read_text("utf8"))
        assert draft["id"] == meta["draft_id"] and Path(meta["draft_fold_path"]) == files["jianying"].parent
        probe = run_hidden_subprocess([ffmpeg_tool("ffprobe"), "-v", "error", "-show_streams", "-show_format",
            "-of", "json", files["video"]], purpose="batch media verification", capture_output=True, timeout=20, check=True)
        info = json.loads(probe.stdout)
        streams = info["streams"]
        assert {s["codec_type"] for s in streams} == {"audio", "video"}
        duration = float(info["format"]["duration"])
        assert abs(duration - 2) < .15
        pictures = run_hidden_subprocess([ffmpeg_tool(), "-nostdin", "-v", "error", "-i", files["video"],
            "-vf", "select='eq(n,6)+eq(n,24)+eq(n,43)'", "-fps_mode", "passthrough",
            "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"],
            purpose="batch pixel verification", capture_output=True, timeout=20, check=True).stdout
        area = 480 * 270
        assert len(pictures) == 3 * area
        ink = [sum(px > 130 for px in pictures[start:start+area]) for start in range(0, len(pictures), area)]
        assert min(ink[0], ink[2]) > ink[1] + 10
        evidence.append(dict(index=row["index"], duration=duration, streams=[s["codec_name"] for s in streams],
                             bright_pixels=ink))
    assert not list((work / "output").rglob(".batch-*"))
    (work / "checked.json").write_text(json.dumps(dict(queue_id=first["queue_id"], cancelled=stopped,
        resumed=completed, calls=calls, media=evidence, original_hashes=before), indent=2), encoding="utf8")
    print(work)
