# SPDX-License-Identifier: GPL-3.0-only
"""Build the arm64 Studio workers and check the exact installed app on both Mac runners."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess

WORKERS = {"twobyte-document": "document", "twobyte-render-worker": "render"}
PRODUCTS = (*WORKERS, "libtwobyte_timeline.dylib", "tubai-proxy")


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_workers(folder, identity):
    records = {}
    for name, role in WORKERS.items():
        data = subprocess.check_output([folder/name, "--studio-build-info"], timeout=15)
        info = json.loads(data)
        require(info.get("role") == role and info.get("commit") == identity["git_sha"]
                and info.get("tree") == identity["studio_tree"] and info.get("version"),
                f"Unexpected {role} build: {info}")
        records[name] = info
    return records


def inspect(folder, identity):
    return dict(workers=check_workers(folder, identity),
                files={name: digest(folder/name) for name in PRODUCTS},
                passed=True)


def build(source, output, identity, run):
    from twobyteasr.system.macos_compatibility import MINIMUM_MACOS
    target = output / "studio-target"
    env = dict(os.environ, MACOSX_DEPLOYMENT_TARGET=MINIMUM_MACOS,
               TWOBYTE_BUILD_COMMIT=identity["git_sha"], TWOBYTE_BUILD_TREE=identity["studio_tree"])
    for project in ("rust-document", "rust-render", "rust-timeline", "rust-proxy"):
        run(["cargo", "build", "--release", "--locked", "--target-dir", target],
            cwd=source/project, env=env, log=output/"studio-build.log", timeout=600)
    folder = target/"release"
    return dict(folder=str(folder), **inspect(folder, identity))


def verified_install(app, identity, directory):
    """Exercise the installed PyInstaller entry with no development environment or inherited service keys."""
    from scripts.macos_build import finder_environment
    require("tmp" in directory.resolve().parts and not directory.exists(), "Fresh disposable directory required")
    directory.mkdir(parents=True)
    directory = directory.resolve()
    exe = app / "Contents/MacOS/2ByteASR"
    env = finder_environment(directory)
    env.update(HOME=str(directory), TMPDIR=str(directory), LOCALAPPDATA=str(directory/"local"),
               APPDATA=str(directory/"roaming"), TWOBYTEASR_DISABLE_UPDATE_CHECK="1")
    env["2BYTEASR_USER_DATA_ROOT"] = str(directory/"local")
    with (directory.parent/"studio-check.log").open("wb") as out:
        proc = subprocess.Popen([exe, "--macos-studio-smoke", directory], cwd=directory,
                                env=env, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = proc.wait(timeout=180)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=10)
            raise
    result = json.loads((directory/"result.json").read_bytes())
    if not result.get("passed"):
        raise RuntimeError(result.get("error", "Frozen Studio verification failed"))
    require(code == 0 and result["passed"] and result["commit"] == identity["git_sha"]
            and result["executable"] == str(exe.resolve()) and result["pid"] == proc.pid,
            f"Unexpected installed Studio check {result}")
    require(result["files"] == inspect(app/"Contents/Frameworks/native", identity)["files"],
            "Installed worker hashes differ")
    return result
