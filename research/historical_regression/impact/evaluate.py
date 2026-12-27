#!/usr/bin/env python3
"""用突變檢驗影響分析：在函式裡放一個小錯，看選出來的測試抓不抓得到，並和只看檔名的選法比較。

    python evaluate.py --repo . --tree /tmp/exp --baseline head.jsonl --mutants 24 --out evaluation.jsonl

--tree 必須是拋棄式的工作樹（git worktree add --detach /tmp/exp <版本>）；每個突變測完就還原，不會動到 --repo。
--baseline 是同一版本未修改時的結果（每行 {"file","sec","cases":{測試:[狀態]}}），用來扣掉原本就失敗的測試。
每個突變另外抽兩組「沒有被選到」的測試一起跑，用來估計漏掉多少：一組會執行到這個函式，一組完全隨機。
變紅的測試會在還原後的工作樹再跑一次，還原後也失敗的算不穩定，不計入。
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import impact  # noqa: E402
from modules import modules_of, product  # noqa: E402

FLIP = {ast.Eq: b"!=", ast.NotEq: b"==", ast.Lt: b">=", ast.LtE: b">", ast.Gt: b"<=", ast.GtE: b"<", ast.Is: b"is not",
        ast.IsNot: b"is", ast.In: b"not in", ast.NotIn: b"in"}


def spots(source, qual):
    """函式裡可以放錯的位置：比較反過來，或條件加上 not。"""
    tree = ast.parse(source)
    node, scope = None, tree.body
    for part in qual.split("."):
        node = next((n for n in scope if getattr(n, "name", None) == part), None)
        if node is None:
            return []
        scope = node.body
    raw = source.encode("utf-8")
    starts = [0]
    for line in raw.split(b"\n"):
        starts.append(starts[-1] + len(line) + 1)
    at = lambda line, col: starts[line - 1] + col  # noqa: E731
    found = []
    for item in ast.walk(node):
        if isinstance(item, ast.Compare) and len(item.ops) == 1 and type(item.ops[0]) in FLIP:
            low, high = at(item.left.end_lineno, item.left.end_col_offset), at(item.comparators[0].lineno, item.comparators[0].col_offset)
            between = raw[low:high]
            if re.fullmatch(rb"\s*(==|!=|<=|>=|<|>|is not|is|not in|in)\s*", between):
                found.append((low, high, b" " + FLIP[type(item.ops[0])] + b" ", item.lineno))
        elif isinstance(item, ast.If) and not isinstance(item.test, ast.Compare):
            low, high = at(item.test.lineno, item.test.col_offset), at(item.test.end_lineno, item.test.end_col_offset)
            found.append((low, high, b"(not (" + raw[low:high] + b"))", item.lineno))
    return found


def run_test(tree, name, seconds):
    with tempfile.TemporaryDirectory(prefix="hrm-eval-") as home:
        env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_TOKEN"))}
        env.update(HOME=home, TMPDIR=home, TEMP=home, TMP=home, LOCALAPPDATA=home + "/local", APPDATA=home + "/roaming", PYTHONUTF8="1",
                   PYTHONDONTWRITEBYTECODE="1", QT_QPA_PLATFORM="offscreen", DASHSCOPE_API_KEY="sk-ci-dummy", PYTHONHASHSEED="0",
                   OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", PYTHONPATH=str(tree))
        xml = Path(home) / "junit.xml"
        try:
            subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "--timeout", "60", name, f"--junitxml={xml}"],
                           cwd=tree, env=env, capture_output=True, timeout=seconds)
        except subprocess.TimeoutExpired:
            return None
        if not xml.exists():
            return None
        states = {}
        for case in ET.parse(xml).getroot().iter("testcase"):
            key = (case.get("classname") or "").split(".")[-1] + "::" + (case.get("name") or "")
            states[key] = "failed" if case.find("failure") is not None or case.find("error") is not None else "ok"
        return states


def broken(before, now):
    """原本通過、現在失敗的測試；整個檔案當掉或卡住時回傳 ["*"]。"""
    if now is None:
        return ["*"]
    return sorted(case for case, state in now.items() if state == "failed" and before.get(case, ["?"])[0] in ("passed", "skipped"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--tree", required=True)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--mutants", type=int, default=24)
    parser.add_argument("--budget", type=int, default=30)
    parser.add_argument("--others", type=int, default=12, help="兩組各抽幾個沒有被選到的測試檔")
    parser.add_argument("--slow", type=float, default=90, help="單獨執行超過幾秒的測試檔不納入，三種選法同樣處理")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    repo = impact.git(args.repo, "rev-parse", "--show-toplevel").strip()
    base = impact.git(args.tree, "rev-parse", "HEAD").strip()
    baseline = {r["file"]: r for r in map(json.loads, open(args.baseline, encoding="utf-8"))}
    stable = {f for f, r in baseline.items() if r["code"] in (0, 1) and r["sec"] <= args.slow and r["cases"]}
    pick = random.Random(args.seed)
    done = set()
    if Path(args.out).exists():
        done = {json.loads(line)["function"] for line in open(args.out, encoding="utf-8")}
    analysis = impact.Analysis(repo, base, base)
    pool = [(p, q) for p in sorted(analysis.index.files) if product(p) and impact.wanted(p) for q in sorted(analysis.index.files[p]["functions"])
            if q != "<module>" and "<locals>" not in q]
    pick.shuffle(pool)
    made = 0
    for path, qual in pool:
        if made >= args.mutants:
            break
        target = Path(args.tree) / path
        original = target.read_bytes()
        try:
            text = original.decode("utf-8")
            choices = spots(text, qual) if "\r\n" not in text else spots(text.replace("\r\n", "\n"), qual)
        except (SyntaxError, UnicodeDecodeError, RecursionError):
            continue
        if len(choices) < 2 or not analysis.coverage.covering(path, qual):
            continue           # 沒有任何測試執行到的函式，三種選法都抓不到，另外統計
        made += 1
        low, high, new, line = pick.choice(choices)
        if f"{path}::{qual}" in done:
            continue
        raw = original.replace(b"\r\n", b"\n")
        changed = raw[:low] + new + raw[high:]
        wait = args.slow * 3 + 60
        try:
            target.write_bytes(changed.replace(b"\n", b"\r\n") if b"\r\n" in original else changed)
            compile(target.read_bytes(), path, "exec")
            started = time.monotonic()
            result = impact.Analysis(repo, base, None) if repo == str(Path(args.tree).resolve()) else impact.Analysis(str(Path(args.tree).resolve()), base, None)
            report = result.report(args.budget)
            took = time.monotonic() - started
            mine = [t["file"] for t in report["tests"]["run"] if t["file"] in stable]
            stem = Path(path).stem
            named = sorted(f for f in stable if stem in f)
            touching = {t["file"] for t in report["tests"]["run"]}
            draw = random.Random(f"{args.seed}:{path}::{qual}")
            reach = sorted({analysis.coverage.tests[i] for i in analysis.coverage.covering(path, qual)} & stable - touching)
            also = sorted(draw.sample(reach, min(args.others, len(reach))))
            rest = sorted(draw.sample(sorted(stable - touching - set(named) - set(reach)), args.others))
            wanted = sorted(set(mine) | set(named) | set(also) | set(rest))
            with ThreadPoolExecutor(args.jobs) as workers:
                states = dict(zip(wanted, workers.map(lambda n: run_test(args.tree, n, wait), wanted)))
        finally:
            target.write_bytes(original)
        red = {name: broken(baseline[name]["cases"], now) for name, now in states.items()}
        red = {name: cases for name, cases in red.items() if cases}
        with ThreadPoolExecutor(args.jobs) as workers:
            again = dict(zip(red, workers.map(lambda n: run_test(args.tree, n, wait), red)))
        shaky = {name for name in red if set(red[name]) <= set(broken(baseline[name]["cases"], again[name]))}
        caught = set(red) - shaky
        row = {"function": f"{path}::{qual}", "line": line, "change": new.decode("utf-8")[:80], "module": modules_of(path)[0], "analysis_seconds": round(took, 1),
               "selected": len(touching), "impact": mine, "filename": named,
               "reaching": len(reach), "reaching_sample": also, "others": rest, "caught": sorted(caught), "unstable": sorted(shaky)}
        with open(args.out, "a", encoding="utf-8") as out:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
        count = lambda names: len(set(names) & caught)  # noqa: E731
        print(f"{path}::{qual}:{line} 影響分析 {count(mine)}/{len(mine)}，檔名 {count(named)}/{len(named)}，"
              f"沒選到但會執行到它 {count(also)}/{len(also)}（共 {len(reach)}），隨機 {count(rest)}/{len(rest)}", flush=True)


if __name__ == "__main__":
    main()
