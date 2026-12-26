"""未變異基準與測試影響圖（SQLite）：哪一行產品程式碼由哪些測試執行。"""
from __future__ import annotations

import json
import sqlite3
import time
import zlib
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(file TEXT, round TEXT, exit INTEGER, status INTEGER, timed_out INTEGER,
    seconds REAL, detail TEXT, PRIMARY KEY(file, round));
CREATE TABLE IF NOT EXISTS tests(test TEXT, round TEXT, file TEXT, outcome TEXT, seconds REAL, counts TEXT,
    message TEXT, PRIMARY KEY(test, round));
CREATE TABLE IF NOT EXISTS lines(path TEXT, file TEXT, data BLOB, PRIMARY KEY(path, file));
CREATE TABLE IF NOT EXISTS arcs(path TEXT, file TEXT, data BLOB, PRIMARY KEY(path, file));
CREATE TABLE IF NOT EXISTS network(file TEXT, round TEXT, host TEXT, times INTEGER, PRIMARY KEY(file, round, host));
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""


def pack(value):
    return zlib.compress(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 6)


def unpack(blob):
    return json.loads(zlib.decompress(blob))


class ImpactMap:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        self._cache = {}

    def record(self, round_name, event, mode):
        file, session = event["file"], event.get("session")
        self.db.execute("DELETE FROM tests WHERE file=? AND round=?", (file, round_name))
        self.db.execute("DELETE FROM network WHERE file=? AND round=?", (file, round_name))
        self.db.executemany("INSERT INTO network VALUES(?,?,?,?)",
                            [(file, round_name, host, times) for host, times in (event.get("network") or {}).items()])
        detail = "" if session is None else json.dumps(session["collect_errors"], ensure_ascii=False)
        self.db.execute("INSERT OR REPLACE INTO runs VALUES(?,?,?,?,?,?,?)",
                        (file, round_name, session["exit"] if session else None, event.get("status"),
                         int(bool(event.get("timed_out"))), session["seconds"] if session else None, detail))
        if session:
            self.db.executemany("INSERT OR REPLACE INTO tests VALUES(?,?,?,?,?,?,?)", [
                (name, round_name, file, row["outcome"], row["seconds"], json.dumps(row["counts"]), row.get("message", ""))
                for name, row in session["tests"].items()])
            if mode:  # 同一個測試檔重新量過，舊的就全部作廢
                self.db.execute("DELETE FROM lines WHERE file=?", (file,))
            for path, data in (session.get("coverage") or {}).items():
                names = sorted({name for contexts in data["lines"].values() for name in contexts})
                number = {name: index for index, name in enumerate(names)}
                lines = {"tests": names, "lines": {line: [number[n] for n in contexts] for line, contexts in data["lines"].items()}}
                self.db.execute("INSERT OR REPLACE INTO lines VALUES(?,?,?)", (path, file, pack(lines)))
                if "arcs" in data:
                    self.db.execute("INSERT OR REPLACE INTO arcs VALUES(?,?,?)", (path, file, pack(data["arcs"])))
        self.db.commit()

    def done(self, round_name):
        return {row[0] for row in self.db.execute("SELECT file FROM runs WHERE round=?", (round_name,))}

    def stable_tests(self):
        """在每一輪基準都通過的測試 -> 平均秒數；只有這些測試有資格殺死變異。

        以「這個檔案跑過幾輪」為準：某一輪整檔崩潰就不算穩定；另一輪還沒跑到則不影響。
        """
        rounds = dict(self.db.execute("SELECT file, COUNT(*) FROM runs GROUP BY file"))
        rows = self.db.execute("SELECT test, file, SUM(outcome='passed'), AVG(seconds), COUNT(*) FROM tests GROUP BY test")
        return {test: seconds for test, file, passed, seconds, count in rows if passed == count == rounds.get(file)}

    def not_passing(self, round_name):
        """這一輪有測試沒通過，或整檔崩潰、逾時的測試檔。"""
        return sorted({row[0] for row in self.db.execute(
            "SELECT file FROM tests WHERE round=? AND outcome NOT IN ('passed', 'xfailed') "
            "UNION SELECT file FROM runs WHERE round=? AND (exit IS NULL OR timed_out)", (round_name, round_name))})

    def touching(self, paths):
        """執行過這些產品檔的測試檔。"""
        return sorted({row[0] for path in paths for row in self.db.execute("SELECT file FROM lines WHERE path=?", (path,))})

    def forget(self, files, round_name=None):
        """刪掉這些測試檔的紀錄，下一次 baseline 會重跑它們。不給輪次就每一輪都刪。"""
        for file in files:
            for table in ("runs", "tests", "network"):
                self.db.execute(f"DELETE FROM {table} WHERE file=?" + (" AND round=?" if round_name else ""),
                                (file, round_name) if round_name else (file,))
            if not self.db.execute("SELECT 1 FROM runs WHERE file=?", (file,)).fetchone():
                self.db.execute("DELETE FROM lines WHERE file=?", (file,))
                self.db.execute("DELETE FROM arcs WHERE file=?", (file,))
        self.db.commit()
        self._cache.clear()

    def lines_for(self, path):
        """{行號: {測試, ...}}；空字串代表匯入／收集時執行。"""
        if path in self._cache:
            return self._cache[path]
        merged = {}
        for (blob,) in self.db.execute("SELECT data FROM lines WHERE path=?", (path,)):
            data = unpack(blob)
            names = data["tests"]
            for line, indexes in data["lines"].items():
                merged.setdefault(int(line), set()).update(names[i] for i in indexes)
        self._cache[path] = merged
        return merged

    def files_for(self, path):
        """(所有執行到的行, {測試檔: 它的測試執行到的行})。盤點用；不展開到每個測試，省記憶體。"""
        ran, by_file = set(), {}
        for file, blob in self.db.execute("SELECT file, data FROM lines WHERE path=?", (path,)):
            data = unpack(blob)
            loading = {index for index, name in enumerate(data["tests"]) if not name}
            ran.update(map(int, data["lines"]))
            tested = {int(line) for line, indexes in data["lines"].items() if not loading.issuperset(indexes)}
            if tested:
                by_file[file] = tested
        return ran, by_file

    def remember_sources(self, digests):
        """記下行號對應的是哪一版原始碼。"""
        self.db.executemany("INSERT OR REPLACE INTO meta VALUES(?,?)", [("source:" + k, v) for k, v in digests.items()])
        self.db.commit()

    def outdated(self, digests):
        """基準之後改過的檔案：行號可能已經對不上，要先重跑基準。"""
        known = dict(self.db.execute("SELECT key, value FROM meta WHERE key LIKE 'source:%'"))
        return sorted(path for path, value in digests.items() if known.get("source:" + path, value) != value)

    def paths(self):
        return [row[0] for row in self.db.execute("SELECT DISTINCT path FROM lines ORDER BY path")]


def run_baseline(impact, pool, files, round_name, mode, timeout=900, progress=print):
    done = impact.done(round_name)
    jobs = [{"job": index, "kind": "baseline", "files": [file], "coverage": mode, "timeout": timeout}
            for index, file in enumerate(files) if file not in done]
    began, count = time.monotonic(), [0]

    def handle(job, event):
        if event["event"] == "baseline":
            impact.record(round_name, event, mode)
        elif event["event"] == "worker_failed":
            impact.record(round_name, {"file": job["files"][0], "session": None, "status": -1}, mode)
        count[0] += 1
        if count[0] % 50 == 0:
            progress(f"[{round_name}] {count[0]}/{len(jobs)} files, {time.monotonic() - began:.0f}s")

    def finished(job, ok):
        if not ok:
            impact.record(round_name, {"file": job["files"][0], "session": None, "status": -1}, mode)
    pool.run(jobs, handle, finished)
