"""規劃、執行與保存變異活動。結果存 SQLite，可中斷續跑，也當快取使用。"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import time
from collections import defaultdict
from pathlib import Path

from . import model, operators, targets
from .sandbox import REPO

SCHEMA = """
CREATE TABLE IF NOT EXISTS mutants(id TEXT PRIMARY KEY, path TEXT, qualname TEXT, line INTEGER, operator TEXT,
    category TEXT, grp TEXT, hot INTEGER, edits TEXT, lines TEXT, source TEXT, rank REAL);
CREATE TABLE IF NOT EXISTS results(id TEXT PRIMARY KEY, stage TEXT, status TEXT, killer TEXT, kind TEXT, detail TEXT,
    ran INTEGER, planned INTEGER, truncated INTEGER, seconds REAL, source TEXT, tests TEXT, finished REAL,
    killer_source TEXT);
CREATE TABLE IF NOT EXISTS unstable(test TEXT PRIMARY KEY, seen INTEGER);
CREATE TABLE IF NOT EXISTS triage(id TEXT PRIMARY KEY, verdict TEXT, reason TEXT);
"""


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        if "killer_source" not in {row[1] for row in self.db.execute("PRAGMA table_info(results)")}:
            self.db.execute("ALTER TABLE results ADD COLUMN killer_source TEXT")
        self.db.row_factory = sqlite3.Row

    def save_mutants(self, mutants, digests):
        self.db.executemany("INSERT OR REPLACE INTO mutants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", [
            (m.ident, m.path, m.qualname, m.line, m.operator, m.category, m.group, int(m.hot),
             json.dumps([vars(e) for e in m.edits], ensure_ascii=False), json.dumps(m.lines), digests[m.path], rank)
            for m, rank in mutants])
        self.db.commit()

    def load(self, where="1=1", parameters=()):
        rows = self.db.execute(f"SELECT * FROM mutants WHERE {where} ORDER BY rank", parameters)
        return [model.Mutant(path=r["path"], qualname=r["qualname"], line=r["line"], operator=r["operator"],
                             category=r["category"], edits=json.loads(r["edits"]), hot=bool(r["hot"]), group=r["grp"],
                             ident=r["id"], lines=json.loads(r["lines"])) for r in rows]

    def result(self, ident):
        return self.db.execute("SELECT * FROM results WHERE id=?", (ident,)).fetchone()

    def put(self, stage, ident, status, source, tests="", planned=0, truncated=False, **row):
        killer_file = row.get("killer", "").split("::", 1)[0]
        self.db.execute("INSERT OR REPLACE INTO results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            ident, stage, status, row.get("killer", ""), row.get("kind", ""), row.get("detail", ""), row.get("ran", 0),
            planned, int(truncated), row.get("seconds", 0.0), source, tests, time.time(),
            file_digest(killer_file) if killer_file else ""))

    def commit(self):
        self.db.commit()


# 同一檔案內各類錯誤的抽樣權重：罕見而危險的領域錯誤優先，常數與一般條件殿後。
CATEGORY_WEIGHT = {"lock_check": 6, "cancel_ineffective": 6, "id_mapping": 6, "gain": 8, "frame_off_by_one": 6,
                   "cache_invalidation": 5, "failure_as_success": 5, "version_check": 4, "skip_save": 4,
                   "skip_validation": 3, "partial_response": 3, "time_shift": 3, "boundary": 3, "early_return": 3,
                   "arithmetic_swap": 2, "ignore_field": 2, "condition_inverted": 2, "statement_removed": 2, "constant": 1}


def uniform(*parts):
    """由文字得到固定的 0–1 數值：抽樣不靠亂數種子，任何機器結果相同。"""
    return int(hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()[:12], 16) / 16 ** 12


def file_digest(path):
    return hashlib.sha256((REPO / path).read_bytes()).hexdigest()[:20]


def universe(paths, impact=None):
    """目標檔案的全部變異，並依「重要性 × 分散度」排出固定順序。

    同一個函式、同一類錯誤不會連續出現；取前 N 個就是第 N 個規模的樣本，後面的階段包含前面的階段。
    """
    groups = targets.assign(paths)
    weights = {group.key: group.weight for group in targets.GROUPS}
    mutants, digests = [], {}
    for path, group in groups.items():
        source = (REPO / path).read_bytes()
        digests[path] = file_digest(path)
        for mutant in operators.generate(path, source):
            mutant.group = group
            mutants.append(mutant)
    by_file, lanes = defaultdict(list), defaultdict(lambda: defaultdict(list))
    for mutant in mutants:
        lanes[(mutant.path, mutant.category)][mutant.qualname].append(mutant)
    for (path, category), functions in lanes.items():
        # 同一類錯誤輪流取自不同函式。
        queues = [sorted(items, key=lambda item: item.ident) for _, items in
                  sorted(functions.items(), key=lambda item: uniform(path, item[0]))]
        size, row = sum(map(len, queues)), 0
        share = CATEGORY_WEIGHT.get(category, 1) * math.sqrt(size)
        offset = uniform(path, category)
        while any(queues):
            for queue in queues:
                if queue:
                    by_file[path].append(((row + offset) / share, queue[0].ident, queue.pop(0)))
                    row += 1
    ranked = []
    sizes = defaultdict(int)
    for path in by_file:
        sizes[groups[path]] += len(by_file[path])
    for path, rows in by_file.items():
        rows.sort(key=lambda row: (row[0], row[1]))
        group = groups[path]
        # 分數越小越先做：檔案份額依大小的平方根，避免巨檔吃掉全部名額。
        share = weights[group] * math.sqrt(len(rows)) / math.sqrt(max(1, sizes[group]))
        for position, (_, _, mutant) in enumerate(rows):
            ranked.append((mutant, (position + 1) / share))
    ranked.sort(key=lambda row: (row[1], row[0].ident))
    return [(mutant, float(index)) for index, (mutant, _) in enumerate(ranked)], digests


class Selector:
    """測試影響分析：由執行到變異行的測試中，挑最聚焦、最快的先跑。"""

    def __init__(self, impact, max_seconds=15.0, max_tests=250, max_files=16):
        self.impact = impact
        self.stable = impact.stable_tests()
        self.max_seconds, self.max_tests, self.max_files = max_seconds, max_tests, max_files
        self.file_weight = self._file_breadth()
        self._rank = {}

    def _file_breadth(self):
        """每個測試檔碰到多少個產品檔：越少越聚焦。"""
        return dict(self.impact.db.execute("SELECT file, COUNT(*) FROM lines GROUP BY file"))

    def file_rank(self, path):
        if path not in self._rank:
            hits = defaultdict(set)
            for line, tests in self.impact.lines_for(path).items():
                for test in tests:
                    if test:
                        hits[test.split("::", 1)[0]].add(line)
            stem = set(Path(path).stem.split("_")) - {"studio", "subtitle", "caption"}
            def score(file):
                shared = len(stem & set(Path(file).stem.split("_")))
                return -(len(hits[file]) * (1 + shared)) / math.sqrt(self.file_weight.get(file, 1) + 5)
            self._rank[path] = {file: index for index, file in enumerate(sorted(hits, key=lambda f: (score(f), f)))}
        return self._rank[path]

    def covering(self, mutant):
        lines = self.impact.lines_for(mutant.path)
        found = set()
        for line in mutant.lines:
            found = lines.get(line, set())
            if found - {""}:
                break
        return found

    def choose(self, mutant):
        """回傳 (測試清單, 是否因上限截斷, 是否在匯入時執行)。"""
        covering = self.covering(mutant)
        imported = "" in covering
        if covering == {""}:  # 模組層級的常數與宣告：沒有專屬測試，用碰過這個檔案的測試
            covering = {test for tests in self.impact.lines_for(mutant.path).values() for test in tests}
        candidates = [test for test in covering if test in self.stable]
        rank = self.file_rank(mutant.path)
        lanes = defaultdict(list)
        for test in candidates:
            lanes[test.split("::", 1)[0]].append(test)
        files = sorted(lanes, key=lambda file: rank.get(file, 10 ** 6))
        for file in files:
            lanes[file].sort(key=lambda test: (self.stable[test], test))
        kept, seconds = [], 0.0
        files_kept = files[:self.max_files]
        position = 0
        while True:
            advanced = False
            for file in files_kept:
                if position < len(lanes[file]):
                    test = lanes[file][position]
                    advanced = True
                    if len(kept) >= self.max_tests or (kept and seconds + self.stable[test] > self.max_seconds):
                        continue
                    kept.append(test)
                    seconds += self.stable[test]
            if not advanced:
                break
            position += 1
        return kept, len(kept) < len(candidates), imported


def execute(store, impact, pool, mutants, stage, selector, progress=print, batch_mutants=40, batch_files=30, force=False):
    """跑一批變異。已有同一份原始碼結果的直接沿用。"""
    stats = defaultdict(int)
    plans, digests, info = defaultdict(list), {}, {}
    for mutant in mutants:
        tests, truncated, imported = selector.choose(mutant)
        # 快取鍵：原始碼與選中的測試檔內容；任何一邊改了就重跑。
        used = sorted({test.split("::", 1)[0] for test in tests})
        parts = [digests.setdefault(name, file_digest(name)) for name in [mutant.path, *used]]
        digest = parts[0] + ":" + hashlib.sha256("".join(parts[1:] + tests).encode("utf-8")).hexdigest()[:20]
        info[mutant.ident] = digest
        previous = store.result(mutant.ident)
        if previous is not None and not force and previous["status"] != model.ENVIRONMENT:
            if previous["source"] == digest or still_killed(previous, parts[0], digests):
                stats["cached"] += 1
                continue
        if not tests:
            covering = selector.covering(mutant) - {""}
            if covering:  # 有測試執行到，但那些測試在這個環境的基準就沒有穩定通過
                status, detail = model.ENVIRONMENT, "every test on this line fails or is unstable in the baseline"
            else:
                status, detail = model.NO_COVERAGE, "no test executes this line"
            store.put(stage, mutant.ident, status, digest, detail=detail)
            stats[status] += 1
            continue
        kind = "hot" if mutant.hot and not imported else "cold"
        plans[(mutant.path, kind)].append((mutant, tests, truncated))
    store.commit()
    jobs, keys, info = [], info, {}
    for (path, kind), rows in sorted(plans.items()):
        rows.sort(key=lambda row: (row[0].line, row[0].ident))
        batch, files = [], set()
        def flush():
            nonlocal batch, files
            if batch:
                jobs.append(make_job(len(jobs), kind, batch, selector.stable))
            batch, files = [], set()
        for row in rows:
            wanted = {test.split("::", 1)[0] for test in row[1]}
            limit = batch_mutants if kind == "hot" else 12
            if batch and (len(batch) >= limit or len(files | wanted) > batch_files):
                flush()
            batch.append(row)
            files |= wanted
            info[row[0].ident] = (row[0], len(row[1]), row[2], keys[row[0].ident], row[1])
        flush()
    jobs.sort(key=lambda job: -len(job["mutants"]) * len(job["files"]))
    began, state = time.monotonic(), {"done": 0, "last": 0.0}
    retry = []

    def save(ident, status, **row):
        mutant, planned, truncated, digest, tests = info.pop(ident)
        store.put(stage, ident, status, digest, tests="\n".join(tests[:40]), planned=planned, truncated=truncated, **row)
        stats[status] += 1
        state["done"] += 1

    def handle(job, event):
        if event["event"] == "mutant" and event["id"] in info:
            status = event.pop("status")
            ident = event.pop("id")
            event.pop("event")
            if status == "no_tests":
                status = model.UNSTABLE
                event["detail"] = "every covering test is unstable in this process"
            if status == model.INVALID and job["kind"] == "hot":
                retry.append(ident)   # 熱替換做不到（閉包、尚未載入）：改用冷啟動
                return
            save(ident, status, **event)
        elif event["event"] == "unstable":
            for test in event["tests"]:
                store.db.execute("INSERT INTO unstable VALUES(?,1) ON CONFLICT(test) DO UPDATE SET seen=seen+1", (test,))
        if time.monotonic() - state["last"] > 30:
            state["last"] = time.monotonic()
            store.commit()
            progress(f"[{stage}] {state['done']} done, {len(info)} left, {time.monotonic() - began:.0f}s {dict(stats)}")

    def finished(job, ok):
        for item in job["mutants"]:
            if item["id"] in info and item["id"] not in retry:
                retry.append(item["id"])
        store.commit()

    pool.run(jobs, handle, finished)
    if retry:
        batches = [retry[i:i + 12] for i in range(0, len(retry), 12)]
        cold = []
        for batch in batches:
            rows = [(info[ident][0], info[ident][4], info[ident][2]) for ident in batch if ident in info]
            if rows:
                cold.append(make_job(len(jobs) + len(cold), "cold", rows, selector.stable))
        stats["cold_retry"] = len(retry)
        retry = []
        pool.run(cold, handle, lambda job, ok: store.commit())
    for ident in list(info):
        save(ident, model.ENVIRONMENT, detail="the worker stopped before this mutant finished")
    store.commit()
    progress(f"[{stage}] finished in {time.monotonic() - began:.0f}s {dict(stats)}")
    return stats


def still_killed(previous, source, digests):
    """殺死只取決於產品檔與殺手所在的測試檔；別的測試增減時，這個結論仍然成立。"""
    if previous["status"] != model.KILLED or not previous["killer"]:
        return False
    if previous["source"].split(":", 1)[0] != source:
        return False
    file = previous["killer"].split("::", 1)[0]
    try:
        return digests.setdefault(file, file_digest(file)) == previous["killer_source"]
    except OSError:
        return False


def make_job(number, kind, rows, seconds):
    tests = {}
    for _, names, _ in rows:
        for name in names:
            tests[name] = round(seconds.get(name, 1.0), 3)
    # 檔案順序固定，讓同一批的測試順序可重現。
    files = sorted({name.split("::", 1)[0] for name in tests})
    return {"job": number, "kind": kind, "files": files, "tests": tests, "timeout": 7200, "mutants": [
        {"id": m.ident, "qualname": m.qualname, "line": m.line, "edits": [vars(e) for e in m.edits], "tests": names}
        for m, names, _ in rows]}
