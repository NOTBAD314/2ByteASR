"""Launch one isolated desktop trial and check all its observed PIDs after exit.

Example (from the W10 checkout with the Studio Python environment):
  python native/tb_playback/bench/run.py hd-n h264 1

This runner never changes the Windows mixer or uses user project folders.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import psutil

BENCH = Path(__file__).resolve().parent
ROOT = BENCH.parents[2]
HOST = ROOT.parents[1]
EVIDENCE = HOST / "tmp" / "opt-w10-evidence"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def environment():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 10):
        raise RuntimeError("use the Windows Studio CPython 3.10 environment")
    if ROOT.parent.name != "tmp" or not (HOST / "sources" / "CURRENT.json").is_file():
        raise RuntimeError("run from an isolated checkout under tmp")
    host = EVIDENCE / "host" / "StudioProbe.exe"
    host.parent.mkdir(parents=True, exist_ok=True)
    base = Path(sys.base_prefix)
    site = Path(sys.prefix) / "Lib" / "site-packages"
    if not (site / "PySide6").is_dir() or not (base / "libs/python310.lib").is_file():
        raise RuntimeError("the Studio environment and CPython development library must be available")
    if not host.exists():
        subprocess.run(
            [
                "rustc",
                "--edition",
                "2024",
                str(BENCH / "studio_host.rs"),
                "-L",
                "native=" + str(base / "libs"),
                "-o",
                str(host),
            ],
            timeout=90,
            check=True,
        )
    # A distinct application identity for both transports. The user's Python
    # mixer session (muted on the test machine) is never reconfigured.
    cfg = host.parent / "pyvenv.cfg"
    if not cfg.exists():
        cfg.write_text(f"home = {base}\ninclude-system-site-packages = false\n", encoding="utf-8")
    packages = EVIDENCE / "Lib" / "site-packages"
    packages.mkdir(parents=True, exist_ok=True)
    sites = [site, site / "win32", site / "win32" / "lib", site / "pythonwin", site / "pywin32_system32"]
    pth = packages / "w10_probe.pth"
    if not pth.exists():
        pth.write_text("\n".join(map(str, sites)) + "\nimport pywin32_bootstrap\n", encoding="utf-8")
    env = dict(os.environ, PYTHONNOUSERSITE="1", PYTHONUTF8="1", PYTHONPATH=os.pathsep.join(map(str, sites)))
    env["PATH"] = os.pathsep.join(
        map(str, [base, sites[-1], HOST / "tools/ffmpeg/bin", HOST / "tools/mpv", env["PATH"]])
    )
    return host, env


def alive(row):
    try:
        p = psutil.Process(row["pid"])
        return p.is_running() and abs(p.create_time() - row["created"]) < 0.001
    except psutil.NoSuchProcess:
        return False


def run(tag, kind, flag, count=50):
    if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,59}", tag):
        raise ValueError("use an alphanumeric run tag")
    host, env = environment()
    out = EVIDENCE / tag
    command = [host, BENCH / "desktop.py", out, kind, str(flag), "--count", str(count)]
    log = EVIDENCE / (tag + ".log")
    if out.exists() or log.exists():
        raise FileExistsError(tag)
    start = time.perf_counter()
    with log.open("x", encoding="utf-8") as stream:
        child = subprocess.Popen(
            command,
            cwd=ROOT,
            env=env,
            stdout=stream,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        proc = psutil.Process(child.pid)
        try:
            status = child.wait(timeout=180)
        except subprocess.TimeoutExpired:
            for p in reversed(proc.children(recursive=True)):
                try:
                    p.kill()
                except psutil.NoSuchProcess:
                    pass
            child.kill()
            child.wait(timeout=5)
            status = 124
        elapsed = time.perf_counter() - start
        print(f"Exit {status} elapsed {elapsed:.2f}s", file=stream)
    result_path = out / "result.json"
    if result_path.exists():
        data = json.loads(result_path.read_text(encoding="utf-8"))
        observed = {p["pid"]: p for snap in data["resources"].values() for p in snap["processes"]}
        until = time.monotonic() + 4
        while any(map(alive, observed.values())) and time.monotonic() < until:
            time.sleep(0.05)
        left = [p for p in observed.values() if alive(p)]
        evidence = {
            "returncode": status,
            "elapsed": elapsed,
            "observed_pids": sorted(observed),
            "still_alive": left,
            "source": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, timeout=4)
            .decode()
            .strip(),
            "host": digest(host),
            "player": digest(BENCH.parent / "target/release/tb_playback.dll") if flag else None,
        }
        (out / "exit.json").write_text(json.dumps(evidence, indent=2), encoding="utf8")
        if left or data["errors"]:
            status = status or 1
    else:
        status = status or 1
    print(tag, "status", status, flush=True)
    print(log.read_text(encoding="utf8", errors="replace")[-680:])
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("kind")
    parser.add_argument("flag", type=int, choices=(0, 1))
    parser.add_argument("--count", type=int, default=50)
    args = parser.parse_args()
    sys.exit(run(args.tag, args.kind, args.flag, args.count))
