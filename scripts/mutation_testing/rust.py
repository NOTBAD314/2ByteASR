"""Rust 合成內核的變異測試：包裝 cargo-mutants。

內核的測試會往上四層找 ``assets/``（字型、筆刷），所以 cargo-mutants 的暫存副本要放在
同樣深度的資料夾裡；直接執行 ``cargo mutants`` 會因為找不到字型而在基準就失敗。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from . import model, sandbox

ENGINE = "native/twobyte_engine"
OUTCOME = {"CaughtMutant": model.KILLED, "MissedMutant": model.SURVIVED, "Unviable": model.COMPILE_ERROR,
           "Timeout": model.TIMEOUT}


def layout(work: Path):
    root = work / "rust"
    copies = root / "copies"
    copies.mkdir(parents=True, exist_ok=True)
    assets = root / "assets"
    if not assets.is_symlink():
        assets.symlink_to(sandbox.REPO / "assets", target_is_directory=True)
    source = root / "source" / ENGINE  # 先複製一份再交給 cargo-mutants；它只在自己的副本裡改
    names = [name for name in sandbox.tracked_files() if name.startswith(ENGINE + "/")]
    if source.exists():
        shutil.rmtree(source)
    for name in names:
        target = root / "source" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sandbox.REPO / name, target)
    link = root / "source" / "assets"
    if not link.is_symlink():
        link.symlink_to(sandbox.REPO / "assets", target_is_directory=True)
    return root, source, copies


def run(work, name, extra, jobs, say):
    if shutil.which("cargo-mutants") is None:
        say("cargo-mutants is not installed: cargo install --locked cargo-mutants")
        return 2
    root, source, copies = layout(work)
    output = root / "runs" / name
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    env = dict(os.environ, TMPDIR=str(copies), CARGO_PROFILE_TEST_OPT_LEVEL="1", CARGO_PROFILE_DEV_OPT_LEVEL="1",
               CARGO_PROFILE_DEV_DEBUG="0", CARGO_PROFILE_TEST_DEBUG="0", CARGO_TERM_COLOR="never")
    env.pop("CARGO_TARGET_DIR", None)
    # 執行期間新增或修改測試不影響結果：cargo-mutants 用的是開始時的那份副本。產品原始碼則不該動。
    tracked = [n for n in sandbox.tracked_files() if n.startswith(ENGINE + "/") and "/src/" in n and "test" not in Path(n).name]
    before = sandbox.tree_hash(sandbox.REPO, tracked)
    command = ["cargo", "mutants", "--dir", str(source), "--output", str(output), "--jobs", str(jobs), "--no-shuffle",
               "--minimum-test-timeout", "60", "--exclude", "crates/tb-py/**", "--colors", "never", *extra]
    say("+", " ".join(command))
    subprocess.run(command, env=env)
    if before != sandbox.tree_hash(sandbox.REPO, tracked):
        raise RuntimeError("tracked Rust sources changed while mutants were running")
    rows = read(root)
    say(json.dumps(Counter(row["status"] for row in rows.values()), ensure_ascii=False))
    return 0 if rows else 2


def read(root: Path):
    """合併 runs/ 底下所有批次的結果。"""
    rows = {}
    for path in sorted(root.glob("runs/*/mutants.out/outcomes.json")):
        for outcome in json.loads(path.read_text("utf-8"))["outcomes"]:
            scenario = outcome["scenario"]
            if not isinstance(scenario, dict) or outcome["summary"] not in OUTCOME:
                continue
            mutant = scenario["Mutant"]
            rows[mutant["name"]] = {"status": OUTCOME[outcome["summary"]], "file": mutant["file"], "crate": mutant["package"],
                                    "genre": mutant["genre"], "function": (mutant.get("function") or {}).get("function_name", "")}
    return rows


def table(root: Path):
    crates = defaultdict(Counter)
    for row in read(root).values():
        crates[row["crate"]][row["status"]] += 1
    return crates
