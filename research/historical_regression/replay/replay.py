#!/usr/bin/env python3
"""把同一組反例放到多個歷史版本上執行，找出「從哪一版開始壞、哪一版修好、現在還在不在」。

    python replay.py --cases cases/case_x.py --versions releases            # 自寫的可移植反例
    python replay.py --tests-from 0.8.8 --tests tests/test_a.py --versions 0.8.7,0.8.8,HEAD
                                                                              # 專案自己的測試，換版本的原始碼

只讀取 Git 物件：每個版本用 ``git archive`` 解到暫存目錄後執行，不會動到工作樹，也不會改任何測試。
版本可用發行版號（見 releases.json）、``releases``（全部發行版）、``HEAD`` 或任意提交。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKIP = ("website/", "docs/assets/", "docs/releases/assets/")
WINDOWS = os.name == "nt"


def git(repo, *args, **kw):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True, **kw).stdout


def releases():
    return json.loads((HERE / "releases.json").read_text("utf-8"))


def resolve(repo, wanted):
    table = {item["version"]: item["commit"] for item in releases()}
    out = []
    for name in wanted.split(","):
        name = name.strip()
        names = list(table) if name == "releases" else [name]
        for item in names:
            commit = git(repo, "rev-parse", "--verify", table.get(item, item) + "^{commit}", text=True).strip()
            if all(commit != known for _, known in out):
                out.append((item, commit))
    return out


def extract(repo, commit, where, *paths, skip=SKIP):
    process = subprocess.Popen(["git", "-C", str(repo), "archive", commit, *paths], stdout=subprocess.PIPE)
    with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
        for member in archive:
            if member.name.startswith(skip):
                continue
            if sys.version_info >= (3, 12):
                archive.extract(member, where, filter="data")
            else:
                archive.extract(member, where)
    if process.wait():
        raise RuntimeError(f"git archive {commit} 失敗")


def prepare(repo, commit, where, cases, tests_from, overlay):
    where.mkdir(parents=True)
    extract(repo, commit, where)
    if tests_from and tests_from != commit:
        conftest = where / "tests/conftest.py"
        keep = conftest.read_bytes() if conftest.exists() else None
        shutil.rmtree(where / "tests", ignore_errors=True)
        extract(repo, tests_from, where, "tests")
        if keep is not None:
            conftest.write_bytes(keep)
        elif conftest.exists():
            conftest.unlink()
    (where / "tests").mkdir(exist_ok=True)
    for case in cases:
        shutil.copy2(case, where / "tests" / case.name)
    if overlay:
        for item in Path(overlay).rglob("*"):
            target = where / item.relative_to(overlay)
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            elif not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(item.resolve(), target)
                except OSError:
                    shutil.copy2(item, target)


def kill(process):
    try:
        if WINDOWS:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass


def outcome(node):
    for tag, name in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
        found = node.find(tag)
        if found is not None:
            return [name, (found.get("message") or "")[:600] + " ## " + (found.text or "")[-500:]]
    return ["passed"]


def run(python, where, files, timeout, compat, extra=None):
    """Run files in one isolated pytest process; returns (exit code, {file: {node: outcome}}, tail)."""
    with tempfile.TemporaryDirectory(prefix="hrm-run-", ignore_cleanup_errors=True) as base:
        base = Path(base)
        env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_TOKEN"))}
        for name in ("home/local", "home/roaming", "tmp"):
            (base / name).mkdir(parents=True)
        env.update(
            HOME=str(base / "home"), TMPDIR=str(base / "tmp"), TEMP=str(base / "tmp"), TMP=str(base / "tmp"),
            LOCALAPPDATA=str(base / "home/local"), APPDATA=str(base / "home/roaming"), PYTHONUTF8="1",
            QT_QPA_PLATFORM="offscreen", DASHSCOPE_API_KEY="sk-ci-dummy", PYTHONHASHSEED="0",
            OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", PYTHONDONTWRITEBYTECODE="1",
            PYTHONPATH=os.pathsep.join([str(HERE), str(where)]), HRM_SOURCE_ROOT=str(where),
            TIMELINE_LAB_SOURCE=str(where),
        )
        env.update(extra or {})
        if env.get("HRM_COV_OUT"):
            env["PYTHONPATH"] = str(HERE / "trace") + os.pathsep + env["PYTHONPATH"]
        report = base / "junit.xml"
        command = [python, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider", "--tb=short", "-ra",
                   *(["-p", "hrm_compat"] if compat else []), *files, f"--junitxml={report}"]
        process = subprocess.Popen(command, cwd=where, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   start_new_session=not WINDOWS)
        try:
            out, _ = process.communicate(timeout=timeout)
            code = process.returncode
        except subprocess.TimeoutExpired:
            kill(process)
            out, _ = process.communicate()
            code = 124
        kill(process)
        cases = {name: {} for name in files}
        stems = {Path(name).stem: name for name in files}
        if report.exists():
            try:
                for node in ET.parse(report).getroot().iter("testcase"):
                    parts = [p for p in (node.get("classname") or "").split(".") + (node.get("name") or "").split(".") if p]
                    owner = next((stems[p] for p in parts if p in stems), files[0])
                    cases[owner][node.get("name") or (parts[-1] if parts else "collection")] = outcome(node)
            except ET.ParseError:
                pass
        return code, cases, "" if code == 0 else out.decode("utf-8", "replace")[-3000:]


def summary(cases, code):
    if not cases:
        return {0: "無測試", 124: "逾時", 5: "無測試"}.get(code, f"無法收集({code})")
    kinds = [item[0] for item in cases.values()]
    bad = sum(kind in ("failed", "error") for kind in kinds)
    if bad:
        return f"失敗 {bad}/{len(kinds)}"
    return "通過" if "passed" in kinds else "跳過"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=str(HERE.parents[2]))
    parser.add_argument("--versions", default="releases")
    parser.add_argument("--cases", nargs="*", default=[], help="放進每一版 tests/ 的可移植反例")
    parser.add_argument("--tests-from", help="改用這一版的 tests/（保留各版自己的 conftest.py）")
    parser.add_argument("--tests", nargs="*", default=[], help="配合 --tests-from 或各版自身的測試檔")
    parser.add_argument("-k", dest="keyword", help="只跑名稱符合的反例，寫法和 pytest 的 -k 相同")
    parser.add_argument("--overlay", help="把這個目錄內的檔案補進每一版（例如 ffmpeg、原生引擎成品）")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--stub-missing", action="store_true", help="此版沒有的名稱改成跳過，而不是整個檔案無法收集")
    parser.add_argument("--no-compat", action="store_true")
    parser.add_argument("--out", help="JSONL；已存在的結果會略過，可續跑")
    parser.add_argument("--work", help="暫存目錄")
    args = parser.parse_args(argv)
    if args.stub_missing:
        os.environ["HRM_STUB_MISSING"] = "1"
    cases = [Path(item).resolve() for item in args.cases]
    files = ["tests/" + case.name for case in cases] + args.tests
    if not files:
        parser.error("需要 --cases 或 --tests")
    versions = resolve(args.repo, args.versions)
    tests_from = resolve(args.repo, args.tests_from)[0][1] if args.tests_from else None
    # A stored result counts only for the same case text and the same way of running it.
    marks = {}
    for index, name in enumerate(files):
        body = cases[index].read_bytes() if index < len(cases) else (tests_from or "").encode()
        way = f"{not args.no_compat}|{args.stub_missing}|{bool(args.overlay)}|{args.keyword or ''}|".encode()
        marks[name] = hashlib.sha256(way + body).hexdigest()[:12]
    only = {"PYTEST_ADDOPTS": f"{os.environ.get('PYTEST_ADDOPTS', '')} -k {shlex.quote(args.keyword)}"} if args.keyword else None
    done = {}
    if args.out and Path(args.out).exists():
        for line in open(args.out, encoding="utf-8"):
            row = json.loads(line)
            if row.get("mark") == marks.get(row["file"]):
                done[row["commit"], row["file"]] = row
    work = Path(args.work or tempfile.mkdtemp(prefix="hrm-replay-"))
    todo, results, lock = queue.Queue(), dict(done), threading.Lock()
    for version, commit in versions:
        wanted = [f for f in files if (commit, f) not in done]
        if wanted:
            todo.put((version, commit, wanted))
    sink = open(args.out, "a", encoding="utf-8") if args.out else None

    def worker():
        while True:
            try:
                version, commit, wanted = todo.get_nowait()
            except queue.Empty:
                return
            where = work / commit[:12]
            shutil.rmtree(where, ignore_errors=True)
            try:
                prepare(args.repo, commit, where, cases, tests_from, args.overlay)
                for name in wanted:
                    if not (where / name).is_file():
                        continue
                    started = time.monotonic()
                    code, found, tail = run(args.python, where, [name], args.timeout, not args.no_compat, only)
                    row = dict(version=version, commit=commit, file=name, mark=marks[name], code=code, cases=found[name], tail=tail,
                               seconds=round(time.monotonic() - started, 1))
                    with lock:
                        results[commit, name] = row
                        if sink:
                            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
                            sink.flush()
            finally:
                shutil.rmtree(where, ignore_errors=True)

    threads = [threading.Thread(target=worker) for _ in range(args.jobs)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if not args.work:
        shutil.rmtree(work, ignore_errors=True)
    for name in files:
        print(name)
        for version, commit in versions:
            row = results.get((commit, name))
            print(f"  {version:<10} {commit[:8]}  {summary(row['cases'], row['code']) if row else '（此版沒有這個檔案）'}")
            for node, item in (row or {}).get("cases", {}).items():
                if item[0] in ("failed", "error"):
                    print(f"      - {node}: {' '.join(item[1].split(' ## ')[0].split())[:150]}")


if __name__ == "__main__":
    main()
