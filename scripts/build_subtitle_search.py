# SPDX-License-Identifier: GPL-3.0-only
"""构建字幕查找引擎 subsearch（「智能查找」用），放进 native/subtitle_search/artifacts/。

用法（在源码树根目录）::

    python -X utf8 scripts/build_subtitle_search.py            # 构建并自检
    python -X utf8 scripts/build_subtitle_search.py --test     # 先跑 cargo test 再构建
    python -X utf8 scripts/build_subtitle_search.py --check    # 只检查已有产物能不能用

只需要 Rust 工具链（rustup），不需要 maturin，也不用显卡。没有这个程序时应用照常运行，
只是查找卡片上没有「智能查找」。

Cargo 的中间产物默认放在用户目录下，不放进源码树；用 ``--target-dir`` 或环境变量
``CARGO_TARGET_DIR`` 改位置。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / "native" / "subtitle_search"
ARTIFACTS = WORKSPACE / "artifacts"
PROGRAM = "subsearch"
PROFILE = "ship"  # native/subtitle_search/Cargo.toml: the release build without debug information
BUILD_MINUTES = 30


def program_name() -> str:
    return PROGRAM + (".exe" if sys.platform == "win32" else "")


def default_target_dir() -> Path:
    configured = os.environ.get("CARGO_TARGET_DIR")
    return Path(configured) if configured else Path.home() / ".twobyteasr-build" / "subtitle-search-target"


def run(command: list[str], target_dir: Path) -> None:
    print("+", " ".join(command), flush=True)
    try:
        subprocess.run(command, cwd=WORKSPACE, env=dict(os.environ, CARGO_TARGET_DIR=str(target_dir)), check=True, timeout=BUILD_MINUTES * 60)
    except FileNotFoundError:
        raise SystemExit(f"找不到命令 {command[0]}。构建需要 Rust 工具链（https://rustup.rs）。")
    except subprocess.TimeoutExpired:
        raise SystemExit(f"{command[0]} 超过 {BUILD_MINUTES} 分钟没有结束，已停止。")
    except subprocess.CalledProcessError as error:
        raise SystemExit(f"{command[0]} 失败，退出码 {error.returncode}。")


def build(target_dir: Path, run_tests: bool) -> Path:
    if run_tests:
        run(["cargo", "test", "--release", "--locked"], target_dir)
    run(["cargo", "build", "--profile", PROFILE, "--locked", "-p", "ss-cli"], target_dir)
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    target = ARTIFACTS / program_name()
    try:
        shutil.copy2(target_dir / PROFILE / program_name(), target)
    except PermissionError:
        raise SystemExit(f"{target} 正被占用（有程序在用它）。关掉从这棵源码树启动的 2ByteASR 再构建。")
    return target


ROWS = [{"cue_id": "a", "text": "迪莫的大招来了", "start_ms": 0, "end_ms": 900}, {"cue_id": "b", "text": "底墨快撤", "start_ms": 1000, "end_ms": 1900}]
CONVERSATION = [
    {"id": 1, "do": "hello"},
    {"id": 2, "do": "update", "update": {"op": "reconcile", "project": {"project_id": "check", "epoch": "1", "revision": 1}, "rows": ROWS}},
    {"id": 3, "do": "search", "query": {"find": {"kind": "text", "text": "迪莫", "match": "smart"}}},
]


def check(program: Path) -> dict:
    """Asks ``program`` for a word and for one that sounds like it, over the same lines the app uses."""
    if sys.platform == "win32" and b"vcruntime140" in program.read_bytes().lower():
        raise SystemExit(f"{program.name} 还依赖 VCRUNTIME140.dll：没装 VC 运行库的电脑上会打不开。"
                         "看 native/subtitle_search/.cargo/config.toml 有没有生效（环境变量 RUSTFLAGS 会盖掉它）。")
    asked = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in CONVERSATION)
    result = subprocess.run([str(program), "serve"], input=asked, capture_output=True, text=True, encoding="utf-8", timeout=60)
    answers = [json.loads(line) for line in result.stdout.splitlines()]
    if result.returncode or len(answers) != len(CONVERSATION) or any("ok" not in answer for answer in answers):
        raise SystemExit(f"{program.name} 没有照约定回答：\n{result.stdout}{result.stderr}")
    hello, _update, found = (answer["ok"] for answer in answers)
    levels = [[span["level"] for caption in row["captions"] for span in caption["spans"]] for row in found["results"]]
    if levels != [["exact"], ["homophone"]]:
        raise SystemExit(f"{program.name} 找到的和应有的不同：{levels}")
    about = dict(contract=hello["contract"], bytes=program.stat().st_size)
    print("自检通过：", json.dumps(about, ensure_ascii=False))
    return about


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target-dir", type=Path, default=None, help="Cargo 中间产物目录")
    parser.add_argument("--test", action="store_true", help="构建前先跑 cargo test")
    parser.add_argument("--check", action="store_true", help="不构建，只检查已有产物")
    args = parser.parse_args()
    if args.check:
        program = ARTIFACTS / program_name()
        if not program.is_file():
            raise SystemExit(f"{ARTIFACTS} 里还没有构建产物。")
    else:
        program = build(args.target_dir or default_target_dir(), args.test)
        print("已构建：", program)
    check(program)


if __name__ == "__main__":
    main()
