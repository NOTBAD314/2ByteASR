#!/usr/bin/env python3
"""高風險函式排名，以及排名方法本身的檢驗。

    python rank.py --repo . [--known 已知缺陷函式.json] --out ../data/ranking.csv

三個訊號各自換成名次百分位後相加：改過的發行版數、函式大小（敘述數）、會走到它的呼叫者數量。
--known 是「已用反例證實有缺陷」的函式清單；給了就印出每種訊號把它們排得多前面（AUC：0.5 等於亂猜，1 為完美）。
"""
from __future__ import annotations

import argparse
import ast
import csv
import json
import lzma
import subprocess
import sys
from bisect import bisect_left, bisect_right
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "impact"))
import static_index  # noqa: E402
from modules import modules_of, product  # noqa: E402


def percentile(values):
    order = sorted(values.values())
    return {key: (bisect_left(order, v) + bisect_right(order, v)) / 2 / len(order) for key, v in values.items()}


def auc(score, positive):
    good = [score[k] for k in positive if k in score]
    rest = sorted(v for k, v in score.items() if k not in positive)
    if not good or not rest:
        return None
    return sum((bisect_left(rest, v) + bisect_right(rest, v)) / 2 for v in good) / len(good) / len(rest)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=str(HERE.parents[2]))
    parser.add_argument("--history", default=str(HERE.parent / "data/function_history.json.xz"), help="函式在各發行版的內容雜湊")
    parser.add_argument("--known")
    parser.add_argument("--out")
    parser.add_argument("--top", type=int, default=25)
    args = parser.parse_args()
    repo = Path(args.repo)
    names = subprocess.run(["git", "-C", str(repo), "ls-files", "*.py"], capture_output=True, text=True, check=True).stdout.split("\n")
    names = [n for n in names if n and product(n)]
    stored = json.loads(lzma.decompress(Path(args.history).read_bytes()))["functions"]
    history = {(path, qual): len({digest for _, digest in rows}) - 1 for path, quals in stored.items() for qual, rows in quals.items()}
    size, called = {}, Counter()
    for path in names:
        text = (repo / path).read_text("utf-8-sig", "replace")
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue

        def walk(body, prefix):
            for node in body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    size[path, prefix + node.name] = sum(isinstance(x, ast.stmt) for x in ast.walk(node))
                elif isinstance(node, ast.ClassDef):
                    walk(node.body, prefix + node.name + ".")

        walk(tree.body, "")
    index = static_index.Index(str(repo), None, wanted=product)
    callers = {unit: len(where) for unit, where in index.callers().items()}
    signals = {"改動版數": {k: history.get(k, 0) for k in size}, "大小": size, "呼叫者數": {k: callers.get(k, 0) for k in size}}
    ranked = {name: percentile(values) for name, values in signals.items()}
    total = {k: (2 * ranked["改動版數"][k] + 2 * ranked["大小"][k] + ranked["呼叫者數"][k]) / 5 for k in size}
    ranked["合併"] = total
    if args.known:
        known = {tuple(item.split("::", 1)) for item in json.loads(Path(args.known).read_text("utf-8"))} & set(size)
        print(f"{len(size)} 個產品函式，其中 {len(known)} 個已用反例證實有缺陷")
        order = sorted(total, key=total.get, reverse=True)
        for name, score in ranked.items():
            order = sorted(score, key=lambda k: (-score[k], k))
            print(f"  {name:<6} AUC {auc(score, known):.2f}；前 5% 含 {sum(k in known for k in order[:len(order) // 20])} 個、前 10% 含 {sum(k in known for k in order[:len(order) // 10])} 個")
    order = sorted(total, key=lambda k: (-total[k], -history.get(k, 0), k))
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="") as handle:
            out = csv.writer(handle, lineterminator="\n")
            out.writerow(["rank", "score", "module", "path", "function", "changed_versions", "statements", "callers"])
            for place, key in enumerate(order[:600], 1):
                out.writerow([place, f"{total[key]:.4f}", modules_of(key[0])[0], *key, history.get(key, 0), size[key], callers.get(key, 0)])
    for key in order[:args.top]:
        print(f"{total[key]:.3f} 改 {history.get(key, 0):>2} 版、{size[key]:>3} 敘述、{callers.get(key, 0):>3} 呼叫者  {key[0]}::{key[1]}")


if __name__ == "__main__":
    main()
