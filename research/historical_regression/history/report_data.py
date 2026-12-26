#!/usr/bin/env python3
"""從演化資料庫產生報告使用的表格。

    python report_data.py evolution.sqlite --fixes ../data/fixes.json --out ../data

輸出：commits.csv（main 每個提交的分類）、releases.csv（每次發行的規模）、files.csv 與 functions.csv（改動次數）、
module_timeline.csv（模組 × 版本）、modules.json（十五個模組的統計）。
檔案搬家以 Git 更名紀錄與唯一檔名接續；函式只在 AST 真的改變時才算一次。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "impact"), str(HERE.parent / "replay")]
from modules import MODULES, canonical_map, modules_of, product  # noqa: E402

KINDS = [
    ("回退", r"\brevert\b|roll ?back|回退|撤销|撤銷"),
    ("發行快照", r"^(2ByteASR|Release|release:|Prepare 2ByteASR|发布准备)[: ]?.*\d\.\d"),
    ("修復", r"\bfix|修复|修復|recover|guard|correct|Repair|Fence|Invalidate|Retain|Allow a bounded|Wait for|Order first-show|Complete "),
    ("功能", r"^feat|\badd\b|新增|改进|改版|支持|support|expose"),
    ("重構", r"refactor|整理|外化|移除|retire|cleanup|rename"),
    ("文件或素材", r"^docs|README|website|download|pictures|文档|说明|素材"),
    ("測試或建置", r"^tests?|^test\(|^ci|^build|CI|fixture|audit"),
]


def kind_of(subject, merge, semantic):
    if merge:
        return "合併"
    for name, rule in KINDS:
        if re.search(rule, subject, re.I if name != "測試或建置" else 0):
            if name == "發行快照" and not semantic:
                return "文件或素材"
            return name
    return "其他" if semantic else "文件或素材"


def write(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        out = csv.writer(handle, lineterminator="\n")
        out.writerow(header)
        out.writerows(rows)
    print(f"{path}: {len(rows)} 列")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("db")
    parser.add_argument("--fixes", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = Path(args.out)
    db = sqlite3.connect(args.db)
    fixes = json.loads(Path(args.fixes).read_text("utf-8"))
    commits = list(db.execute("select sha,parents,date,subject,version,merge from commits where on_main=1 order by n"))
    head = commits[-1][0]
    lineage = {}
    changes = defaultdict(list)
    for sha, status, old, new, ast_changed in db.execute(
            "select f.sha,f.status,f.old_path,f.path,f.ast_changed from file_change f join commits c on c.sha=f.sha "
            "where c.on_main=1 and c.merge=0 order by c.n"):
        changes[sha].append((status, old, new, ast_changed))
    names = {p for rows in changes.values() for _, a, b, _ in rows for p in (a, b) if p}
    alive = set()
    for sha, *_ in commits:
        for status, old, new, _ in changes.get(sha, ()):
            if status.startswith("D"):
                alive.discard(new or old)
            else:
                alive.add(new)
                if old and status.startswith("R"):
                    alive.discard(old)
    current = [p for p in alive if p.endswith(".py")]
    lineage = canonical_map([p for p in names if p.endswith(".py")], current)

    functions = defaultdict(list)
    for sha, path, qual, kind, size in db.execute(
            "select f.sha,f.path,f.qual,f.kind,f.nstmt from func_change f join commits c on c.sha=f.sha "
            "where c.on_main=1 and c.merge=0 order by c.n"):
        functions[sha].append((lineage.get(path, path), qual, kind, size))

    rows, version_of, release_rows = [], {}, defaultdict(Counter)
    for sha, parents, date, subject, version, merge in commits:
        count = Counter()
        for path, _, kind, _ in functions.get(sha, ()):
            count["測試" if path.startswith("tests/") else "產品" if product(path) else "其他", kind] += 1
        semantic = bool(functions.get(sha))
        version_of[sha] = version or "0.1"
        kind = kind_of(subject, merge, semantic)
        rows.append([sha[:10], date, version or "0.1", kind, len(changes.get(sha, ())),
                     count["產品", "add"], count["產品", "mod"], count["產品", "del"], count["產品", "move"],
                     count["測試", "add"], count["測試", "mod"], count["測試", "del"], subject[:120]])
        bucket = release_rows[version or "0.1"]
        bucket["commits"] += 1
        for (where, what), number in count.items():
            bucket[where, what] += number
    write(out / "commits.csv", ["commit", "date", "version", "kind", "files", "func_added", "func_modified", "func_deleted",
                                "func_moved", "tests_added", "tests_modified", "tests_deleted", "subject"], rows)
    kinds = Counter(r[3] for r in rows)
    by_release = Counter(f["version"] for f in fixes)
    write(out / "releases.csv", ["version", "commits", "func_added", "func_modified", "func_deleted", "func_moved",
                                 "tests_added", "tests_modified", "tests_deleted", "documented_fixes"],
          [[v, b["commits"], b["產品", "add"], b["產品", "mod"], b["產品", "del"], b["產品", "move"], b["測試", "add"],
            b["測試", "mod"], b["測試", "del"], by_release.get(v, 0)] for v, b in release_rows.items()])

    touched, mod, first, last = Counter(), Counter(), {}, {}
    func_rows = defaultdict(lambda: [0, 0, None, None, 0])
    timeline = defaultdict(Counter)
    module_commits, module_pairs, module_funcs = defaultdict(set), Counter(), Counter()
    for sha, *_ in commits:
        paths, seen = set(), set()
        for path, qual, kind, size in functions.get(sha, ()):
            if not product(path):
                continue
            paths.add(path)
            item = func_rows[path, qual]
            item[0 if kind == "mod" else 1] += 1
            item[2] = item[2] or version_of[sha]
            item[3] = version_of[sha]
            item[4] = size or item[4]
            main_module = modules_of(path)[0]
            timeline[main_module][version_of[sha], kind] += 1
            module_funcs[main_module] += kind == "mod"
        for path in paths:
            touched[path] += 1
            first.setdefault(path, version_of[sha])
            last[path] = version_of[sha]
            seen.add(modules_of(path)[0])
        for a in seen:
            module_commits[a].add(sha)
    # 模組間的共同變更：以函式改動量加權的餘弦相似度，整包發佈的提交才不會讓所有模組看起來都相關
    vector = defaultdict(Counter)
    for sha, *_ in commits:
        for path, qual, kind, _ in functions.get(sha, ()):
            if product(path) and kind == "mod":
                vector[modules_of(path)[0]][sha] += 1
    totals = Counter()
    for v in vector.values():
        totals.update(v)
    share = {m: {s: n / totals[s] for s, n in v.items()} for m, v in vector.items()}
    current_set = set(current)
    write(out / "files.csv", ["path", "module", "commits_changing_code", "first_version", "last_version", "exists"],
          [[p, modules_of(p)[0], n, first[p], last[p], int(p in current_set)] for p, n in touched.most_common()])
    write(out / "functions.csv", ["path", "function", "modified", "added", "first_version", "last_version", "statements"],
          [[p, q, *v] for (p, q), v in sorted(func_rows.items(), key=lambda t: (-t[1][0], t[0])) if v[0] >= 3])
    order = list(release_rows)
    write(out / "module_timeline.csv", ["module", "version", "added", "modified", "deleted", "moved"],
          [[m, v, timeline[m][v, "add"], timeline[m][v, "mod"], timeline[m][v, "del"], timeline[m][v, "move"]]
           for m in MODULES for v in order if any(timeline[m][v, k] for k in ("add", "mod", "del", "move"))])
    modules = {}
    for name in MODULES:
        files = [(p, n) for p, n in touched.most_common() if modules_of(p)[0] == name]
        funcs = sorted(((v[0], p, q) for (p, q), v in func_rows.items() if modules_of(p)[0] == name), reverse=True)
        mine = [f for f in fixes if name in f["modules"]]
        families = Counter(x for f in mine for x in f["families"])
        partners = Counter()
        for f in mine:
            for other in f["modules"]:
                if other != name:
                    partners[other] += 1
        modules[name] = dict(
            files=len([p for p in current if product(p) and modules_of(p)[0] == name]), commits=len(module_commits[name]),
            function_changes=module_funcs[name], fixes=len(mine), fix_releases=len({f["version"] for f in mine}),
            top_files=files[:12], top_functions=[[p, q, n] for n, p, q in funcs[:12]], families=families.most_common(8),
            fixed_together=partners.most_common(6))
    (out / "modules.json").write_text(json.dumps(modules, ensure_ascii=False, indent=1), "utf-8")
    print("提交分類", dict(kinds), "head", head[:10], "總修復", len(fixes))


if __name__ == "__main__":
    main()
