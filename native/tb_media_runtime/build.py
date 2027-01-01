"""Build the opt-in Windows runtime into this checkout only."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile

CRATE = Path(__file__).resolve().parent
ROOT = CRATE.parents[1]


def stage(source, destination):
    destination.parent.mkdir(exist_ok=True, parents=True)
    if source.resolve() != destination.resolve():
        with NamedTemporaryFile(dir=destination.parent, delete=False) as tmp:
            pending = Path(tmp.name)
        try:
            shutil.copyfile(source, pending)
            pending.replace(destination)
        finally:
            pending.unlink(missing_ok=True)
    print(hashlib.sha256(destination.read_bytes()).hexdigest(), destination)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument(
        "--target-dir", type=Path, default=Path(os.environ.get("CARGO_TARGET_DIR", CRATE / "target"))
    )
    args.add_argument("--offline", action="store_true")
    args.add_argument("--timeline", action="store_true", help="Also build the W9 Python extension")
    args.add_argument(
        "--diagnostics", action="store_true", help="Build test-only executables outside the entry path"
    )
    opts = args.parse_args()
    if sys.platform != "win32":
        args.error("The first shared backend requires Windows DX12")
    target = opts.target_dir.resolve()
    env = dict(os.environ, CARGO_TARGET_DIR=str(target), PYO3_PYTHON=sys.executable)
    release = target / "release"
    output = CRATE / "target/release"
    flags = ["--offline"] if opts.offline else []

    def build(crate, *features):
        subprocess.run(
            ["cargo", "build", "--release", "--locked", *flags, *features],
            cwd=crate,
            env=env,
            check=True,
            timeout=900,
        )

    build(CRATE, "--lib")
    build(CRATE, "--no-default-features", "--bin", "tb_media_export")
    build(CRATE.parent / "tb_playback", "--features", "python", "--bin", "tb_hevc_worker")
    for name in ("tb_hevc_worker.exe", "tb_media_export.exe", "tb_media_runtime.dll"):
        stage(release / name, output / name)
    if opts.timeline:
        subprocess.run(
            [sys.executable, ROOT / "scripts/build_timeline_canvas.py", "--target-dir", target],
            cwd=ROOT,
            env=env,
            check=True,
            timeout=950,
        )
    if opts.diagnostics:
        build(CRATE, "--no-default-features", "--example", "device_failure")
        build(CRATE.parent / "tb_playback", "--example", "process_loopback")
        print("Test examples:", release / "examples")
    sys.path.insert(0, str(ROOT))
    from twobyteasr.playback.native_media_runtime import extension

    print("API", extension().API_VERSION)


if __name__ == "__main__":
    main()
