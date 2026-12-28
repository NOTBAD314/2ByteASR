#!/usr/bin/env python3
"""十五個模組的風險檔案（MODULES.md）。

    python module_report.py --repo . --out ../MODULES.md

資料來源都在 ../data：modules.json（改動與修復統計）、ranking.csv（函式排名）、coverage.json.xz（測試實際執行過的函式）、
defects.json（已證實的缺陷）、red_tests.json（現行版本沒有通過的測試檔，沒有時略過）。
"""
from __future__ import annotations

import argparse
import csv
import json
import lzma
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
sys.path.insert(0, str(HERE.parent / "impact"))
from impact import Coverage  # noqa: E402
from modules import MODULES, modules_of, product  # noqa: E402
from structure import functions  # noqa: E402

KINDS = {"regression": "曾正常後來壞掉", "latent": "功能第一次出現就有", "partial": "只修好部分情形", "structure": "結構問題"}


def short(path):
    return path.replace("twobyteasr/", "")


def main():
    import ast
    import subprocess
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=str(HERE.parents[2]))
    parser.add_argument("--out", default=str(HERE.parent / "MODULES.md"))
    args = parser.parse_args()
    stats = json.loads((DATA / "modules.json").read_text("utf-8"))
    ranking = [r for r in csv.DictReader(open(DATA / "ranking.csv", encoding="utf-8"))]
    defects = json.loads((DATA / "defects.json").read_text("utf-8"))
    red_file = DATA / "red_tests.json"
    red = json.loads(red_file.read_text("utf-8")) if red_file.exists() else []
    names = subprocess.run(["git", "-C", args.repo, "ls-files", "*.py"], capture_output=True, text=True, check=True).stdout.split("\n")
    names = [n for n in names if n and product(n)]
    coverage = Coverage(json.loads(lzma.decompress((DATA / "coverage.json.xz").read_bytes())), names)
    total, never, single, unseen = defaultdict(int), defaultdict(int), defaultdict(int), defaultdict(list)
    for path in names:
        module = modules_of(path)[0]
        try:
            tree = ast.parse((Path(args.repo) / path).read_text("utf-8-sig", "replace"))
        except SyntaxError:
            continue
        for qual, node in functions(tree):
            size = sum(isinstance(x, ast.stmt) for x in ast.walk(node))
            if size < 3:
                continue
            tests = coverage.covering(path, qual)
            total[module] += 1
            if not tests:
                never[module] += 1
                unseen[module].append((size, path, qual))
            elif len(tests) == 1:
                single[module] += 1
    lines = ["# 十五個重點模組的風險檔案", "",
             "由 `history/module_report.py` 從 `data/` 產生。數字的意義：", "",
             "- **改動提交**：main 上真的改到函式內容的提交；註解、空白與換行不算。多數提交是整版快照，次數代表「出現在幾次發行或修正裡」。",
             "- **修復**：發行說明中列出的使用者可見修復，共 216 項，一項可同時屬於多個模組。",
             "- **測試缺口**：現行版本在 Linux 跑完全部測試檔時，三個敘述以上、卻沒有任何測試執行到的函式。只在 Windows 執行的程式碼也會算在內。",
             "- **高風險函式**：依改過的版本數、函式大小與呼叫者數排名；這個排名的準確度見 [REPORT.md](REPORT.md)。", "",
             "## 總表", "",
             "| 模組 | 檔案 | 改動提交 | 函式修改 | 歷史修復 | 有修復的版本 | 沒有測試執行到 | 只有一個測試檔執行到 | 仍開著的已證實缺陷 |",
             "|---|--:|--:|--:|--:|--:|--:|--:|---|"]
    opened = {m: [d for d in defects if m in d["modules"] and not d.get("fixed")] for m in MODULES}
    for m in MODULES:
        s = stats[m]
        share = f"{never[m]}/{total[m]}（{never[m] * 100 // max(1, total[m])}%）"
        lines.append(f"| [{m}](#{m.lower()}) | {s['files']} | {s['commits']} | {s['function_changes']} | {s['fixes']} | {s['fix_releases']} | {share} | "
                     f"{single[m]} | {'、'.join(d['id'] for d in opened[m]) or '—'} |")
    lines.append("")
    for m in MODULES:
        s = stats[m]
        lines += [f"## {m}", ""]
        lines.append("**高風險檔案**：" + "、".join(f"`{short(p)}`（{n}）" for p, n in s["top_files"][:6]))
        lines.append("")
        lines.append("**高風險函式**")
        lines.append("")
        chosen = [r for r in ranking if r["module"] == m][:8]
        lines += ["| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |", "|---|--:|--:|--:|--:|"]
        for r in chosen:
            lines.append(f"| `{short(r['path'])}::{r['function']}` | {r['changed_versions']} | {r['statements']} | {r['callers']} | "
                         f"{len(coverage.covering(r['path'], r['function']))} |")
        lines += ["", "**主要共同變更模組**（同一項修復同時涉及）：" + ("、".join(f"{k}（{n}）" for k, n in s["fixed_together"]) or "—"), "",
                  f"**歷史修復次數**：{s['fixes']} 項，分布在 {s['fix_releases']} 個版本", "",
                  "**回歸類型**：" + ("、".join(f"{k}（{n}）" for k, n in s["families"]) or "—"), "",
                  f"**測試缺口**：{never[m]} 個函式沒有任何測試執行到，{single[m]} 個只有一個測試檔執行到。最大的幾個："
                  + "、".join(f"`{short(p)}::{q}`（{n} 敘述）" for n, p, q in sorted(unseen[m], reverse=True)[:5]), ""]
        mine = [r for r in red if m in r.get("modules", ())]
        if mine:
            both = sum(r["kind"] != "只在 Windows 失敗" for r in mine)
            lately = sorted((r for r in mine if r.get("last_green")), key=lambda r: [int(n) for n in r["since"].split(".")], reverse=True)
            lines += [f"**沒有通過的測試檔**：{len(mine)} 個在 Windows 沒有通過，其中 {both} 個在 Linux 也沒有通過；多數是測試過期，不等於 {len(mine)} 個缺陷。"
                      + ("最近才開始失敗的：" + "、".join(f"`{r['file'].replace('tests/', '')}`（{r['since']}）" for r in lately[:8]) if lately else ""), ""]
        repaired = [d for d in defects if m in d["modules"] and d.get("fixed")]
        if repaired:
            lines += ["**已修復的問題**：" + "、".join(f"{d['id']} {d['title']}（{d['introduced']} {'壞掉' if d['kind'] == 'regression' else '起就有'}，{d['fixed']} 修好）" for d in repaired), ""]
        lines += ["**仍然保留的歷史問題**", ""]
        lines += [f"- {d['id']}（{KINDS[d['kind']]}，{d['introduced']} 起）{d['title']}" for d in opened[m]] or ["- 本次沒有證實到仍開著的問題；不代表沒有。"]
        lines.append("")
    Path(args.out).write_text("\n".join(lines).rstrip() + "\n", "utf-8")
    print(args.out, len(lines), "行")


if __name__ == "__main__":
    main()
