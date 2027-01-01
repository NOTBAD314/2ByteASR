"""Exercise the actual windowless entry and the supervised child, including UTF-8 pipes."""
import json
from pathlib import Path
import subprocess
import time

import psutil
import pytest

from tests.automation_fixtures import movie, offline_env
from twobyteasr.automation.intake import StableFiles
from twobyteasr.automation.profile import AutomationProfile, automation_root
from twobyteasr.automation.queue_store import QueueStore
from twobyteasr.automation.report import launcher
from twobyteasr.automation.cli import INVALID, FAILED, BUSY, BUDGET, CANCELLED
from twobyteasr.system.processes import popen_hidden_subprocess, stop_process_tree


def run_cli(scratch, *args, code=0):
    proc = popen_hidden_subprocess([*launcher(), "--batch", "--json-events", *map(str, args)],
        purpose="batch integration test", own_process_tree=True, env=offline_env(scratch),
        cwd=scratch, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        stdout, stderr = proc.communicate(timeout=90)
    finally:
        if proc.poll() is None:
            stop_process_tree(proc)
    assert proc.returncode == code, (stdout[-1800:], stderr[-900:])
    assert stdout.strip()
    return [json.loads(line) for line in stdout.splitlines()]


def test_dry_run_uses_shared_plan_and_does_not_create_outputs(tmp_path):
    scratch = tmp_path / "CLI 工作目录"
    inputs = scratch / "素材"
    inputs.mkdir(parents=True)
    for name in ["01.mp4", "02.MOV", "03.wav", "04.txt"]:
        (inputs / name).write_bytes(name.encode())
    profile = AutomationProfile(exports=("srt", "ass", "jianying", "video"),
                                naming_template="{index:02d}-{stem}", output_dir="配方目录")
    profile.save(scratch / "计划.json")
    outputs = scratch / "指定目录"
    before = set((automation_root() / "queues").glob("*"))
    rows = run_cli(scratch, "--input", "素材/01.mp4", "--input", "素材/*.mp4", "素材",
                   "--profile", "计划.json", "--dry-run", "--output-dir", outputs)
    assert len(rows) == 3 and all(row["event"] == "plan" for row in rows)
    assert Path(rows[0]["outputs"]["video"]) == outputs / "01-01" / "01-01.mp4"
    assert rows[0]["outputs"]["jianying"].endswith("draft_content.json")
    assert not outputs.exists() and not (scratch / "calls.jsonl").exists()
    assert before == set((automation_root() / "queues").glob("*"))


@pytest.mark.parametrize("args", [
    ["--max-cost-usd", "-1"], ["--max-cost-usd", "nan"], ["--only", "1"], ["--input", "missing.mp4"],
    ["--resume", "123", "--profile", "abc"], ["--watch", "not-there"], ["--unknown-option"],
])
def test_bad_arguments_are_json(tmp_path, args):
    result = run_cli(tmp_path, *args, code=INVALID)
    assert result[0]["event"] == "error" and result[0]["exit_code"] == INVALID


def test_cli_supervisor_and_resume(tmp_path):
    scratch = tmp_path / "fake"
    scratch.mkdir()
    source = movie(tmp_path / "样本 01.mp4")
    fail = scratch / f"fail-{source.stem}"
    fail.touch()
    args = ("--input", source, "--max-cost-usd", 0)
    failed = run_cli(scratch, *args, code=FAILED)
    assert "离线注入" in failed[-2]["error"], failed
    assert failed[0]["event"] == "queue" and failed[-1]["counts"]["failed"] == 1
    store = QueueStore.open(failed[0]["queue_id"])
    with store.lease():
        assert run_cli(scratch, "--resume", store.id, code=BUSY)[0]["exit_code"] == BUSY
    fail.unlink()
    resumed = run_cli(scratch, "--resume", store.directory, "--only", 1)
    report = json.loads(Path(resumed[-1]["path"]).read_text("utf8"))
    assert report["counts"]["done"] == 1
    assert "开始录制" in Path(report["items"][0]["outputs"]["srt"]).read_text("utf-8-sig")
    again = run_cli(scratch, "--resume", store.id)
    assert again[-2]["restored"] is True
    log = (scratch / "calls.jsonl").read_text("utf8").splitlines()
    assert len(log) == 2 and all(not psutil.pid_exists(json.loads(line)["pid"]) for line in log)


def test_cli_budget_never_reaches_worker(tmp_path):
    src = movie(tmp_path / "test.mp4")
    profile = AutomationProfile(recognition_plan="cloud_long").save(tmp_path / "paid.json")
    result = run_cli(tmp_path, "--input", src, "--profile", profile, "--max-cost-usd", .01, code=BUDGET)
    assert result[-1]["budget_blocked"] and not (tmp_path / "calls.jsonl").exists()


def test_watch_requires_stable_size_and_time_and_excludes_own_film(tmp_path):
    clip = tmp_path / "input.mp4"
    clip.write_bytes(b"part")
    output = tmp_path / "rendered"
    output.mkdir()
    (output / ".2byteasr-batch.json").write_text("{}")
    (output / "out.mp4").write_bytes(b"do not queue")
    watcher = StableFiles(tmp_path, stable_seconds=2)
    assert not watcher.poll(0)
    clip.write_bytes(b"more parts")
    assert not watcher.poll(1) and not watcher.poll(2.5)
    assert watcher.poll(3) == [clip]
    assert not watcher.poll(20)
    clip.write_bytes(b"replacement")
    assert not watcher.poll(21)
    assert watcher.poll(24) == [clip]


def test_real_watch_pause_resume_and_cancel(tmp_path):
    watch = tmp_path / "watch"
    scratch = tmp_path / "fake"
    watch.mkdir()
    source = movie(tmp_path / "ep.mp4")
    output = tmp_path / "events.jsonl"
    with output.open("wb") as log:
        process = popen_hidden_subprocess([*launcher(), "--batch", "--watch", str(watch),
            "--stable-seconds", ".4", "--json-events", "--control-stdin"],
            purpose="watch test", own_process_tree=True, env=offline_env(scratch),
            stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT)
        def send(command):
            process.stdin.write((command + "\n").encode())
            process.stdin.flush()
        def until(marker):
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline and process.poll() is None:
                text = output.read_text("utf8", errors="replace")
                if '"state": "failed"' in text:
                    pytest.fail(text[-1200:])
                if marker in text:
                    return
                time.sleep(.05)
            pytest.fail(output.read_text("utf8")[-1500:])
        try:
            until('"event": "queue"')
            send("pause")
            until('"command": "pause"')
            source.rename(watch / source.name)
            time.sleep(.8)
            assert not (scratch / "calls.jsonl").exists()
            send("resume")
            until('"state": "done"')
            send("cancel")
            assert process.wait(timeout=20) == CANCELLED
        finally:
            if process.poll() is None:
                stop_process_tree(process)
            process.stdin.close()
    assert len((scratch / "calls.jsonl").read_text("utf8").splitlines()) == 1
    assert json.loads(output.read_text("utf8").splitlines()[-1])["cancelled"]


def test_missing_explicit_input_does_not_stop_valid_clip(tmp_path):
    clip = movie(tmp_path / "good.mp4")
    result = run_cli(tmp_path / "scratch", "--input", tmp_path / "gone.mp4", clip, code=FAILED)
    assert result[-1]["counts"]["done"] == result[-1]["counts"]["failed"] == 1
