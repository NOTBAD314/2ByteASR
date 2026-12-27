#!/usr/bin/env python3
"""函式層級的因果確認：把壞版本裡的「一個函式」換成好版本的寫法，看反例是否轉為通過。

    python causal.py --good 1.2.1 --bad 1.2.2 --case cases/case_editing_core.py --node test_x [--node …]

步驟：在壞版本執行反例並記錄實際執行到的函式 → 與兩版之間有修改的函式取交集 → 逐一替換並重跑。
反例轉為通過，才會把該函式列為「已由反例證實」；其餘只算候選。單一函式都不足以翻轉時，改以檔案為單位再試。
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import queue
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "impact")]
import replay  # noqa: E402

TRACE = HERE / "trace"


def functions(source):
    """{限定名: (起行, 迄行, AST 文字)}"""
    out = {}

    def visit(owner, prefix):
        for node in owner.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                out[prefix + node.name] = (first, node.end_lineno, ast.dump(node, annotate_fields=False))
            elif isinstance(node, ast.ClassDef):
                visit(node, prefix + node.name + ".")
            elif isinstance(node, (ast.If, ast.Try)):
                visit(node, prefix)

    visit(ast.parse(source), "")
    return out


def show(repo, commit, path):
    done = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:{path}"], capture_output=True)
    return done.stdout.decode("utf-8-sig", "replace") if done.returncode == 0 else None


def listing(repo, commit):
    return {line for line in replay.git(repo, "ls-tree", "-r", "--name-only", commit, text=True).splitlines() if line.endswith(".py")}


def counterpart(path, there):
    if path in there:
        return path
    same = [p for p in there if p.rsplit("/", 1)[-1] == path.rsplit("/", 1)[-1] and p.startswith("twobyteasr/") == path.startswith("twobyteasr/")]
    return same[0] if len(same) == 1 else None


def swap(text, spans, qual, other):
    """text 中 qual 的原始碼換成 other（好版本的原始碼片段）。"""
    lines = text.splitlines(keepends=True)
    first, last, _ = spans[qual]
    return "".join(lines[:first - 1]) + other.rstrip("\r\n") + "\n" + "".join(lines[last:])


def snippet(text, spans, qual):
    first, last, _ = spans[qual]
    return "".join(text.splitlines(keepends=True)[first - 1:last])


def run_nodes(python, where, file, nodes, timeout, trace=None):
    chosen = where / ".hrm-select.json"
    chosen.write_text(json.dumps({file: sorted({n.split("[", 1)[0].replace("::", ".") for n in nodes})}), "utf-8")
    os.environ["HRM_SELECT"] = ""      # 只透過 extra 傳遞，避免執行緒互相影響
    extra = {"HRM_SELECT": str(chosen)}
    if trace:
        extra.update(HRM_COV_OUT=str(trace), HRM_COV_ROOT=str(where))
    code, cases, tail = replay.run(python, where, [file], timeout, True, extra)
    return cases[file], tail


def status(cases, node):
    found = cases.get(node)
    return found[0] if found else "missing"


def analyse(repo, good, bad, case, nodes, *, tests_from=None, overlay=None, python=sys.executable, jobs=3, timeout=180, log=print,
            only=()):
    base = Path(tempfile.mkdtemp(prefix="hrm-causal-"))
    try:
        file = f"tests/{Path(case).name}" if case and Path(case).is_file() else case
        extra_cases = [Path(case).resolve()] if case and Path(case).is_file() else []
        trees = [base / f"t{i}" for i in range(jobs)]
        replay.prepare(repo, bad, trees[0], extra_cases, tests_from, overlay)
        for other in trees[1:]:
            shutil.copytree(trees[0], other, symlinks=True)
        trace = base / "trace"
        trace.mkdir()
        cases, tail = run_nodes(python, trees[0], file, nodes, timeout, trace)
        broken = [n for n in nodes if status(cases, n) in ("failed", "error")]
        if not broken:
            return dict(error="反例在壞版本沒有失敗", outcomes={n: status(cases, n) for n in nodes}, tail=tail[-600:])
        executed = {}
        for item in trace.glob("*.tsv"):
            for row in item.read_text("utf-8").split("\n"):
                parts = row.split("\t")
                if len(parts) == 3:
                    executed.setdefault(parts[0], set()).add(int(parts[1]))
        there = listing(repo, good)
        candidates, whole = [], {}
        for path, lines in sorted(executed.items()):
            if path.startswith("tests/") or not path.endswith(".py"):
                continue
            now, source = show(repo, bad, path), counterpart(path, there)
            before = show(repo, good, source) if source else None
            if now is None or before is None:
                continue
            if now == before:
                continue
            a, b = functions(before), functions(now)
            whole[path] = before
            for qual, (first, last, digest) in b.items():
                if first in lines and qual in a and a[qual][2] != digest and (
                        not only or any(text in f"{path}::{qual}" for text in only)):
                    candidates.append((path, qual, swap(now, b, qual, snippet(before, a, qual))))
        log(f"  執行到且有修改的函式 {len(candidates)} 個；檔案 {len(whole)} 個")

        def attempt(items):
            todo, found, lock = queue.Queue(), [], threading.Lock()
            for item in items:
                todo.put(item)

            def worker(where):
                while True:
                    try:
                        path, qual, text = todo.get_nowait()
                    except queue.Empty:
                        return
                    target = where / path
                    original = target.read_bytes()
                    try:
                        target.write_text(text, "utf-8", newline="")
                        result, _ = run_nodes(python, where, file, broken, timeout)
                        flipped = [n for n in broken if status(result, n) == "passed"]
                        if flipped:
                            with lock:
                                found.append(dict(path=path, function=qual, fixes=flipped))
                    finally:
                        target.write_bytes(original)

            threads = [threading.Thread(target=worker, args=(t,)) for t in trees]
            [t.start() for t in threads]
            [t.join() for t in threads]
            return found

        found = attempt(candidates)
        explained = {n for item in found for n in item["fixes"]}
        files = attempt([(p, "（整個檔案）", text) for p, text in whole.items()]) if set(broken) - explained and not only else []
        return dict(broken=broken, candidates=[f"{p}::{q}" for p, q, _ in candidates], functions=found, files=files)
    finally:
        shutil.rmtree(base, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=str(HERE.parents[2]))
    parser.add_argument("--good", required=True)
    parser.add_argument("--bad", required=True)
    parser.add_argument("--case", required=True, help="可移植反例檔，或配合 --tests-from 的 tests/test_x.py")
    parser.add_argument("--node", action="append", required=True)
    parser.add_argument("--tests-from")
    parser.add_argument("--overlay")
    parser.add_argument("--only", action="append", default=[],
                        help="只試「路徑::函式」含有這段文字的候選；已經知道要查哪裡時，不必把幾百個函式都換一遍")
    parser.add_argument("--stub-missing", action="store_true")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--out")
    args = parser.parse_args()
    if args.stub_missing:
        os.environ["HRM_STUB_MISSING"] = "1"
    good, bad = (replay.resolve(args.repo, v)[0][1] for v in (args.good, args.bad))
    tests_from = replay.resolve(args.repo, args.tests_from)[0][1] if args.tests_from else None
    result = dict(good=args.good, bad=args.bad, case=Path(args.case).name, nodes=args.node,
                  **analyse(args.repo, good, bad, args.case, args.node, tests_from=tests_from, overlay=args.overlay, python=args.python, jobs=args.jobs, only=args.only))
    print(json.dumps(result, ensure_ascii=False, indent=1))
    if args.out:
        with open(args.out, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(result, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
