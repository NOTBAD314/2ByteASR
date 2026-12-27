#!/usr/bin/env python3
"""重建 data/ 裡給影響分析使用的資料。

    python build_data.py lineage  --repo . --out ../data                 # 各發行版的函式雜湊（只讀 Git）
    python build_data.py cochange --repo . --out ../data --ref main      # 小型提交的共同變更（只讀 Git）
    python build_data.py coverage --repo . --out ../data --run --jobs 5  # 逐一執行測試檔並記錄實際執行到的函式

coverage 會執行整套測試，四核心約一到兩小時；發佈後重建一次即可。中斷後可用同一個指令續跑。
"""
from __future__ import annotations

import argparse
import gzip
import json
import lzma
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "replay")]
from modules import canonical_map, product  # noqa: E402
from static_index import _read_blobs, git, python_files, scan  # noqa: E402


def dump(path, data):
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    Path(path).write_bytes(lzma.compress(text, preset=6) if str(path).endswith(".xz") else text)
    print(f"{path}: {Path(path).stat().st_size / 1024:.0f} KB")


def _hashes(job):
    blob, source = job
    item = scan("x.py", source.decode("utf-8-sig", "replace"))
    return blob, {q: v[2] for q, v in item["functions"].items() if q != "<module>"} if item else {}


def lineage(repo, out, jobs):
    """每個函式在各發行版的寫法；只記錄有變化的版本。"""
    import replay

    releases = [r for r in replay.releases() if "-" not in r["version"] or r["version"].endswith("withdrawn")]
    trees = []
    for item in releases:
        trees.append({p: b for p, b in python_files(repo, item["commit"]).items() if product(p)})
    blobs = sorted({b for tree in trees for b in tree.values()})
    contents = _read_blobs(repo, blobs)
    with ProcessPoolExecutor(jobs) as pool:
        table = dict(pool.map(_hashes, contents.items(), chunksize=32))
    current = [p for p in python_files(repo, releases[-1]["commit"]) if product(p)]
    rows = defaultdict(dict)
    for number, tree in enumerate(trees):
        moved = canonical_map(tree, current)
        now = {}
        for path, blob in tree.items():
            for qual, value in table[blob].items():
                now[moved[path], qual] = value
        for key, value in now.items():
            row = rows[key].setdefault("r", [])
            if not row or row[-1][1] != value:
                row.append([number, value])
        for key, item in rows.items():
            if key not in now and item["r"][-1][1]:
                item["r"].append([number, ""])
    functions = defaultdict(dict)
    for (path, qual), item in rows.items():
        functions[path][qual] = item["r"]
    dump(Path(out) / "function_history.json.xz", dict(
        versions=[[r["version"], r["commit"], r["date"]] for r in releases], functions=functions))
    return functions


def cochange(repo, out, ref, largest=60):
    """小型提交（≤ largest 個產品檔案）裡常一起改的檔案。整包發佈的提交沒有鑑別力，不計入。"""
    log = git(repo, "log", "--no-merges", "--name-only", "--format=%x00%H", ref)
    current = [p for p in python_files(repo, ref) if product(p)]
    groups = []
    for block in log.split("\0")[1:]:
        files = [p for p in block.split("\n")[1:] if product(p)]
        if 2 <= len(files) <= largest:
            moved = canonical_map(files, current)
            groups.append({moved[p] for p in files} & set(current))
    alone, pair = Counter(), Counter()
    for group in groups:
        for a in group:
            alone[a] += 1
            for b in group:
                if a != b:
                    pair[a, b] += 1
    table = defaultdict(list)
    for (a, b), times in pair.items():
        share = times / alone[a]
        lift = share / (alone[b] / max(1, len(groups)))
        if times >= 3 and share >= 0.4 and lift >= 1.5:
            table[a].append([b, round(share, 2), times])
    table = {a: sorted(rows, key=lambda r: (-r[1], -r[2]))[:8] for a, rows in table.items()}
    print(f"小型提交 {len(groups)} 個，有共同變更紀錄的檔案 {len(table)} 個")
    dump(Path(out) / "cochange.json", table)


def pack_coverage(repo, out, rows, results, base):
    """rows: [(測試檔, ['path\\tfirstline\\tname', …])]"""
    tests = [name for name, _ in rows]
    spans = {}
    files = {p for _, found in rows for p in {r.split("\t", 1)[0] for r in found} if p.endswith(".py") and product(p)}
    for path in files:
        full = Path(repo) / path
        if full.is_file():
            item = scan(path, full.read_text("utf-8-sig", "replace"))
            if item:
                spans[path] = sorted((v[0], v[1], q) for q, v in item["functions"].items() if q != "<module>")
    owners, sizes = defaultdict(set), []
    for number, (_, found) in enumerate(rows):
        units = set()
        for row in found:
            path, line, name = row.split("\t")
            if path not in spans:
                continue
            line = int(line)
            if name == "<module>":
                units.add((path, "<module>"))
                continue
            for first, last, qual in spans[path]:      # 巢狀函式與推導式算在外層函式
                if first <= line <= last:
                    units.add((path, qual))
                    break
                if first > line:
                    break
        sizes.append(len(units))
        for unit in units:
            owners[unit].add(number)
    sets, numbers, functions = [], {}, defaultdict(dict)
    for (path, qual), who in sorted(owners.items()):
        key = tuple(sorted(who))
        if key not in numbers:
            numbers[key] = len(sets)
            sets.append([key[0], *(b - a for a, b in zip(key, key[1:]))])
        functions[path][qual] = numbers[key]
    dump(Path(out) / "coverage.json.xz", dict(
        base=base, tests=tests, seconds=[results.get(t, {}).get("sec", 5) for t in tests], sizes=sizes,
        known={t: r["bad"] for t, r in results.items() if r.get("bad")}, functions=functions, sets=sets))
    print(f"{len(tests)} 個測試檔、{sum(map(len, functions.values()))} 個函式、{len(sets)} 種不同的測試集合")


def coverage(repo, out, python, jobs, timeout, log, execute):
    import replay

    log = Path(log)
    done = {}
    if log.exists():
        for line in gzip.open(log, "rt", encoding="utf-8"):
            row = json.loads(line)
            done[row["file"]] = row
    files = sorted(p for p in python_files(repo) if p.startswith("tests/") and p.rsplit("/", 1)[-1].startswith("test_"))
    if execute:
        todo, lock = queue.Queue(), threading.Lock()
        for name in files:
            if name not in done:
                todo.put(name)

        def worker():
            while True:
                try:
                    name = todo.get_nowait()
                except queue.Empty:
                    return
                with tempfile.TemporaryDirectory(prefix="hrm-cov-", ignore_cleanup_errors=True) as folder:
                    started = time.monotonic()
                    code, cases, _ = replay.run(python, Path(repo), [name], timeout, False, dict(HRM_COV_OUT=folder, HRM_COV_ROOT=str(repo)))
                    found = set()
                    for item in Path(folder).glob("*.tsv"):
                        found.update(item.read_text("utf-8").split("\n"))
                bad = sum(v[0] in ("failed", "error") for v in cases[name].values()) or (1 if code not in (0, 5) else 0)
                row = dict(file=name, sec=round(time.monotonic() - started, 1), bad=bad, code=code, found=sorted(found))
                with lock:
                    done[name] = row
                    with gzip.open(log, "at", encoding="utf-8") as handle:
                        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                    if len(done) % 50 == 0:
                        print(f"{len(done)}/{len(files)}", flush=True)

        threads = [threading.Thread(target=worker) for _ in range(jobs)]
        [t.start() for t in threads]
        [t.join() for t in threads]
    rows = [(name, done[name]["found"]) for name in files if name in done]
    pack_coverage(repo, out, rows, done, git(repo, "rev-parse", "HEAD").strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=["lineage", "cochange", "coverage"])
    parser.add_argument("--repo", default=str(HERE.parents[2]))
    parser.add_argument("--out", default=str(HERE.parent / "data"))
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2)))
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--log", default=str(Path(tempfile.gettempdir()) / "hrm-coverage.jsonl.gz"))
    parser.add_argument("--run", action="store_true", help="實際執行測試；省略時只用既有的紀錄重新打包")
    args = parser.parse_args()
    args.repo = str(Path(args.repo).resolve())
    Path(args.out).mkdir(parents=True, exist_ok=True)
    if args.what == "lineage":
        lineage(args.repo, args.out, args.jobs)
    elif args.what == "cochange":
        cochange(args.repo, args.out, args.ref)
    else:
        coverage(args.repo, args.out, args.python, args.jobs, args.timeout, args.log, args.run)


if __name__ == "__main__":
    main()
