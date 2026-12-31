"""Opt-in rescue entry and background bridge. Never starts Studio."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent


def event(name, **fields):
    print(json.dumps(dict(event=name, **fields), ensure_ascii=False), flush=True)


def launch(worker, frozen, output, *, control=subprocess.PIPE, progress=subprocess.PIPE, managed=False):
    """Pass immutable UTF-8 snapshot bytes. Caller drains progress and owns wait()."""
    with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as tmp:
        tmp.write(frozen)
    try:
        proc = subprocess.Popen(
            [str(worker), tmp.name, str(output)], stdin=control, stdout=progress,
            env=dict(os.environ, TWOBYTE_RENDER_PIPE="1" if managed else "0"),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except BaseException:
        Path(tmp.name).unlink(missing_ok=True)
        raise
    return proc, Path(tmp.name)


def command():
    # Avoid buffered read-ahead across confirmation and cancellation, and avoid
    # holding a Python buffered reader lock at interpreter shutdown.
    data = bytearray()
    while len(data) < 32:
        b = os.read(sys.stdin.fileno(), 1)
        if not b:
            return b""
        if b == b"\n":
            return data.strip()
        data.extend(b)
    return b""


def forward_cancel(proc):
    # Only the bridge holds the write end. Its death also closes the control pipe.
    try:
        while command() not in (b"cancel", b""):
            pass
    finally:
        proc.stdin.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--worker", type=Path, default=HERE / "target/release/twobyte-render-worker.exe")
    parser.add_argument("--rescue-ass", action="store_true", help="接受舊版 ASS 柔化陰影差異")
    parser.add_argument("--inspect", action="store_true", help="只列出快照及素材")
    parser.add_argument("--encoder", choices=["h264_nvenc", "libx264"], default="h264_nvenc")
    parser.add_argument("--bitrate-k", type=int, default=10000)
    parser.add_argument("--maxrate-k", type=int, default=12000)
    parser.add_argument('--confirm', action='store_true', help='等待標準輸入 render 才繼續')
    a = parser.parse_args()
    start = time.monotonic()
    worker = a.worker.resolve(strict=True)
    out = a.output.absolute()
    if out.exists() or out.suffix.lower() != ".mp4" or not out.parent.is_dir():
        parser.error("請選擇現有目錄下未使用的 MP4 名稱")
    with tempfile.TemporaryDirectory(prefix="twobyte-rescue-") as private:
        os.environ["2BYTEASR_USER_DATA_ROOT"] = private
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        event("reading")
        from snapshot import load, build
        # Disk parsing and import of the existing subtitle compiler are independent.
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as pool:
            def read_project():
                return load(a.project, worker), time.monotonic()
            pending = pool.submit(read_project)
            import importlib
            for module in ("PySide6.QtWidgets", "twobyteasr.exports.export_timeline",
                           "twobyteasr.exports.video_export", "twobyteasr.rendering.ass_compiler"):
                importlib.import_module(module)
            doc, read = pending.result()
        event("snapshot", read_s=read-start, imports_and_read_s=time.monotonic()-start)
        compiled = time.monotonic()
        job = build(doc, rescue_ass=a.rescue_ass)
        job.update(encoder=a.encoder, bitrate_k=a.bitrate_k, maxrate_k=a.maxrate_k)
        frozen = json.dumps(job, ensure_ascii=False, allow_nan=False).encode()
        event("planned", snapshot_s=time.monotonic()-compiled, bytes=len(frozen), output=str(out),
              assets=job["assets"], clips=len(job["video"]), tracks=len(job["audio"]),
              captions=job["ass"].count("Dialogue:"), duration_ms=job["duration_ms"])
        if a.inspect:
            return 0
        if a.confirm:
            event("confirm")
            if command() != b"render":
                event("cancelled")
                return 3
        proc, path = launch(worker, frozen, out, control=subprocess.PIPE if a.confirm else sys.stdin,
                            progress=sys.stdout, managed=a.confirm)
        try:
            if a.confirm:
                threading.Thread(target=forward_cancel, args=(proc,), daemon=True).start()
            return proc.wait()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except Exception as exc:
        event("refused", reason=str(exc))
        sys.exit(2)
