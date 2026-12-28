"""變異測試的工作者程序。

* 讀 stdin 的 JSON 工作、在 fd 3（或 ``--out`` 檔）寫 JSON 事件。
* POSIX：先載入 Qt / numpy / pytest，再 fork；一個變異只要幾十毫秒的額外成本。
* Windows：沒有 fork，每個變異開一個新的 Python（``--once``），慢但行為一致。

這支程式在隔離副本裡執行，由 pool.py 啟動，不供人直接使用。
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import inject  # noqa: E402  (stdlib only)

CAN_FORK = hasattr(os, "fork")
PLATFORM_FAILURE = 70  # 工作者自己的錯誤；絕不能算成測試殺死變異
CHILD_MEMORY = 4 * 1024 ** 3


def preload():
    """第三方套件先載入一次；產品模組絕不能在這裡載入。"""
    import importlib
    for name in ("pytest", "_pytest.assertion.rewrite", "unittest.mock", "coverage", "numpy", "PIL.Image",
                 "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "requests", "pypinyin",
                 "xml.etree.ElementTree", "sqlite3", "wave", "multiprocessing", "concurrent.futures"):
        try:
            importlib.import_module(name)
        except ImportError:
            pass


class Emitter:
    def __init__(self, stream):
        self.stream = stream

    def __call__(self, **event):
        self.stream.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
        self.stream.flush()


def prepare_environment(root: Path):
    """每次執行都有自己的使用者資料根目錄；conftest.py 會沿用。"""
    root.mkdir(parents=True, exist_ok=True)
    os.environ["TWOBYTEASR_TEST_ROOT"] = str(root)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ["PYTHONUTF8"] = "1"
    tempfile.tempdir = None


def pytest_arguments(files):
    return ["-q", "--no-header", "-p", "no:cacheprovider", "-W", "ignore", "--tb=short", *files]


def limit_child():
    if os.name == "nt":
        return
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        resource.setrlimit(resource.RLIMIT_DATA, (CHILD_MEMORY, CHILD_MEMORY))
    except (ValueError, OSError):
        pass
    die_with_parent()


def die_with_parent():
    """上層被中止時不留孤兒。Windows 由主程式的 Job／taskkill 負責。"""
    if sys.platform.startswith("linux"):
        import ctypes
        ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG


# ---- 變異 -------------------------------------------------------------------

class Equivalent(Exception):
    """變異後的位元組碼與原本相同，不必執行測試。"""


def mutated_sources(repo: Path, edits):
    """edits（dict 串列）-> {絕對路徑: 變異後 bytes}。只讀隔離副本，不寫檔。"""
    from model import Edit, apply_edits
    grouped = {}
    for edit in edits:
        edit = Edit(**edit)
        grouped.setdefault(edit.path, []).append(edit)
    return {str(repo / path): apply_edits((repo / path).read_bytes(), group) for path, group in grouped.items()}


def activate(repo: Path, mutant, spec_dir: Path):
    """在目前程序啟用變異，並讓之後開的 Python 子程序也帶著它。"""
    sources = mutated_sources(repo, mutant["edits"])
    loaded = {inject._norm(getattr(module, "__file__", "") or "")
              for module in list(sys.modules.values()) if getattr(module, "__file__", None)}
    for path, source in sources.items():
        if inject._norm(path) not in loaded:
            compile(source, path, "exec", dont_inherit=True)  # 不能編譯要在這裡就報，不可變成「收集失敗＝殺死」
    first = mutant["edits"][0]
    original = (repo / first["path"]).read_bytes()
    # 變異可能把多行併成一行；編輯起點所在的行在前後兩個版本都一定還在同一個函式裡。
    line = original[:first["start"]].count(b"\n") + 1
    if len(mutant["edits"]) == 1:
        (path, source), = sources.items()
        if inject.is_equivalent(path, original, source, line):
            raise Equivalent("bytecode is identical")
    spec_dir.mkdir(parents=True, exist_ok=True)
    spec = spec_dir / "mutant.json"
    spec.write_text(json.dumps({"sources": {k: v.decode("utf-8") for k, v in sources.items()}}), "utf-8")
    os.environ[inject.SPEC_ENV] = str(spec)
    inject.install_hook(sources)
    for path, source in sources.items():
        if inject._norm(path) in loaded:
            inject.hot_swap(path, source, line)


# ---- 單次執行（冷啟動 / 基準） -------------------------------------------------

def run_session(job, emit, repo: Path):
    """在目前程序跑一次 pytest。job: files, only, stop, mutant, coverage, root。"""
    import pytest
    from plugin import Recorder
    root = Path(job["root"])
    prepare_environment(root)
    if job.get("mutant"):
        try:
            activate(repo, job["mutant"], root / "mutant-spec")
        except SyntaxError as exc:
            emit(event="mutant_failed", status="compile_error", detail=str(exc)[:300])
            return
        except (ValueError, LookupError, Equivalent) as exc:
            emit(event="mutant_failed", status="equivalent" if isinstance(exc, Equivalent) else "invalid",
                 detail=str(exc)[:300])
            return
    coverage = None
    if job.get("coverage"):
        import coverage as coverage_module
        # 掛在 Python 的 atexit／fork 上會干擾；全部手動開關。
        coverage = coverage_module.Coverage(
            data_file=None, branch=job["coverage"] == "branch", config_file=False,
            include=[str(repo / "twobyteasr" / "*"), str(repo / "*.py")],
            omit=[str(repo / "twobyteasr" / "acceptance" / "*"), str(repo / "tests" / "*"), str(repo / "scripts" / "*")],
            messages=False)
        coverage.start()
    recorder = Recorder(coverage,
                        stop_at_failure=bool(job.get("stop")), only=job.get("only"),
                        on_result=(lambda name, row: emit(event="test", test=name, **row)) if job.get("stream") else None)
    if job.get("only"):
        recorder.only_order = job["only"]
    os.chdir(repo)
    sys.argv = ["pytest"]
    began = time.perf_counter()
    try:
        code = int(pytest.main(pytest_arguments(job["files"]), plugins=[recorder]))
    except SystemExit as exc:
        code = 3 if exc.code is None else int(exc.code) if isinstance(exc.code, int) else 3
    result = {"event": "session", "exit": code, "tests": recorder.tests, "collect_errors": recorder.collect_errors[:20],
              "seconds": round(time.perf_counter() - began, 3)}
    if coverage is not None:
        coverage.stop()
        result["coverage"] = coverage_summary(coverage, repo)
    emit(**result)


def coverage_summary(coverage, repo):
    """{檔: {"lines": {行: [測試]}, "arcs": [[從, 到]]}}；只有 branch 模式才有 arcs。"""
    data = coverage.get_data()
    summary = {}
    for name in data.measured_files():
        try:
            relative = Path(name).relative_to(repo).as_posix()
        except ValueError:
            continue
        summary[relative] = {"lines": {str(line): contexts for line, contexts in data.contexts_by_lineno(name).items()}}
        if data.has_arcs():
            summary[relative]["arcs"] = sorted(list(arc) for arc in data.arcs(name) or ())
    return summary


# ---- fork 執行 ----------------------------------------------------------------

def wait_child(pid, read_fd, timeout, stall=None):
    """讀完子程序輸出；逾時、或 `stall` 秒沒有任何進展，就把整個 process group 殺掉。回傳 (bytes, status 或 None)。"""
    import select
    stall = stall or timeout
    chunks, deadline = [], time.monotonic() + timeout
    moved = time.monotonic()
    timed_out = False
    while True:
        remaining = min(deadline, moved + stall) - time.monotonic()
        if remaining <= 0:
            timed_out = True
            break
        ready, _, _ = select.select([read_fd], [], [], min(remaining, 1.0))
        if ready:
            block = os.read(read_fd, 1 << 16)
            if not block:
                break
            chunks.append(block)
            moved = time.monotonic()
        else:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:  # 子程序已結束，但它開的孫程序還握著管線
                kill_group(pid)
                while select.select([read_fd], [], [], 0)[0]:
                    block = os.read(read_fd, 1 << 16)
                    if not block:
                        break
                    chunks.append(block)
                os.close(read_fd)
                return b"".join(chunks), status
    kill_group(pid)
    os.close(read_fd)
    _, status = os.waitpid(pid, 0)
    return b"".join(chunks), None if timed_out else status


def kill_group(pid):
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def fork_call(function, timeout, stall=None):
    """在 fork 出來的程序執行 function(emit)，回傳 (事件串列, 結束狀態)。"""
    sys.stdout.flush()
    read_fd, write_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        code = PLATFORM_FAILURE
        try:
            os.setsid()
            os.close(read_fd)
            limit_child()
            stream = os.fdopen(write_fd, "wb", buffering=0)
            function(Emitter(stream))
            code = 0
        except BaseException:
            traceback.print_exc()
        finally:
            try:
                sys.stdout.flush(); sys.stderr.flush()
            except Exception:
                pass
            os._exit(code)
    os.close(write_fd)
    output, status = wait_child(pid, read_fd, timeout, stall)
    events = []
    for line in output.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    return events, status


class DiskSnapshot:
    """每個變異跑完，把使用者資料根目錄還原成收集完成時的樣子。"""

    def __init__(self, root: Path):
        self.root = root
        self.files, self.folders = {}, set()
        for folder, names, files in os.walk(root):
            self.folders.add(folder)
            for name in files:
                path = os.path.join(folder, name)
                stat = os.lstat(path)
                data = None
                if stat.st_size < 4 * 1024 * 1024 and not os.path.islink(path):
                    with open(path, "rb") as handle:
                        data = handle.read()
                self.files[path] = (stat.st_mtime_ns, stat.st_size, data)

    def restore(self):
        for folder, names, files in os.walk(self.root, topdown=True):
            for name in list(names):
                path = os.path.join(folder, name)
                if path not in self.folders:
                    names.remove(name)
                    if os.path.islink(path):
                        os.unlink(path)
                    else:
                        shutil.rmtree(path, ignore_errors=True)
            for name in files:
                path = os.path.join(folder, name)
                known = self.files.get(path)
                if known is None:
                    _unlink(path)
                    continue
                stat = os.lstat(path)
                if (stat.st_mtime_ns, stat.st_size) != known[:2] and known[2] is not None:
                    with open(path, "wb") as handle:
                        handle.write(known[2])
                    os.utime(path, ns=(known[0], known[0]))
        for folder in self.folders:
            os.makedirs(folder, exist_ok=True)
        for path, (mtime, _size, data) in self.files.items():
            if data is not None and not os.path.lexists(path):
                with open(path, "wb") as handle:
                    handle.write(data)
                os.utime(path, ns=(mtime, mtime))


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


class ForkRuntime:
    """收集完成後的主迴圈：先跑未變異對照，再逐個變異，最後對照殺手測試。"""

    def __init__(self, repo: Path):
        self.repo = repo

    def run_items(self, names, items, session, mutant, stop, timeout, root, stall):
        def child(emit):
            from plugin import Recorder
            recorder = Recorder(stop_at_failure=stop, on_result=lambda name, row: emit(event="test", test=name, **row))
            session.config.pluginmanager.register(recorder, "mutation-recorder")
            if mutant is not None:
                try:
                    activate(self.repo, mutant, root / "mutant-spec")
                except SyntaxError as exc:
                    emit(event="mutant_failed", status="compile_error", detail=str(exc)[:300])
                    return
                except (ValueError, LookupError, Equivalent) as exc:
                    emit(event="mutant_failed", status="equivalent" if isinstance(exc, Equivalent) else "invalid",
                         detail=str(exc)[:300])
                    return
            chosen = [items[name] for name in names if name in items]
            session.shouldstop = False
            for index, item in enumerate(chosen):
                following = chosen[index + 1] if index + 1 < len(chosen) else None
                item.config.hook.pytest_runtest_protocol(item=item, nextitem=following)
                if session.shouldstop:
                    break
            emit(event="finished")
        return fork_call(child, timeout, stall)

    def serve(self, job, items, session, emit):
        """變異逐一執行；殺手測試之後在未變異狀態重跑兩次，不穩定的剔除並重做受影響的變異。

        靠前面的測試留下的狀態才失敗的，也不算抓到：那個測試對這個變異不再採用，改看其他測試。"""
        root = Path(job["root"])
        snapshot = DiskSnapshot(root)
        seconds = job["tests"]
        missing = [name for name in seconds if name not in items]
        if missing:
            emit(event="missing_tests", tests=missing[:50], count=len(missing))
        banned, favourites, pending = set(), {}, list(job["mutants"])
        refused = {mutant["id"]: set() for mutant in pending}

        def measure(names, mutant):
            floor = job.get("floor", 12.0)
            limit = 5 * sum(seconds[name] for name in names) + floor
            # 每跑完一個測試就有一筆輸出；卡在其中一個（例如無窮迴圈）不必等到總上限。
            stall = 5 * max(seconds[name] for name in names) + floor
            events, status = self.run_items(names, items, session, mutant, True, limit, root, stall)
            snapshot.restore()
            return judge(events, status, len(names))

        def attempt(mutant):
            skipped = refused[mutant["id"]]
            names = [name for name in mutant["tests"] if name in items and name not in banned | skipped]
            if not names:
                return {"status": "survived", "ran": len(skipped)} if skipped else {"status": "no_tests"}
            liked = [name for name in favourites.get(mutant["qualname"], ()) if name in names]
            names = liked + [name for name in names if name not in liked]
            began = time.perf_counter()
            row = measure(names, mutant)
            row["seconds"] = round(time.perf_counter() - began, 3)
            if not caught_without_help(row, names, lambda some, changed: measure(some, mutant if changed else None)):
                return dict(row, helped=True)
            if row.get("killer"):
                best = favourites.setdefault(mutant["qualname"], [])
                if row["killer"] not in best:
                    best.insert(0, row["killer"])
            return row

        for _round in range(4):
            results = [(mutant, seen_twice(attempt(mutant), lambda: attempt(mutant))) for mutant in pending]
            killers = {row["killer"] for _, row in results if row.get("killer") and not row.get("helped")}
            crashed = [mutant for mutant, row in results if row.get("kind") == "crash" or row["status"] == "timeout"]
            suspects = killers | {name for mutant in crashed for name in mutant["tests"] if name in items} - banned
            unstable = self.recheck([name for name in seconds if name in suspects], seconds, items, session, snapshot, root)
            pending = []
            for mutant, row in results:
                helped = row.pop("helped", False)
                if helped:
                    refused[mutant["id"]].add(row["killer"])
                doubtful = helped or row.get("killer") in unstable or (
                    (row.get("kind") == "crash" or row["status"] == "timeout") and unstable & set(mutant["tests"]))
                if doubtful and _round < 3:
                    pending.append(mutant)
                    continue
                if doubtful:
                    row = dict(row, status="unstable")
                emit(event="mutant", id=mutant["id"], **row)
            banned |= unstable
            if unstable:
                emit(event="unstable", tests=sorted(unstable))
            if not pending:
                break

    def recheck(self, names, seconds, items, session, snapshot, root):
        """未變異狀態下的對照組。回傳沒有每次都通過的測試。"""
        unstable = set()
        for _round in range(2):
            names = [name for name in names if name not in unstable]
            if not names:
                break
            limit = max(60.0, 6 * sum(seconds[name] for name in names) + 60)
            stall = max(60.0, 6 * max(seconds[name] for name in names) + 60)
            events, _status = self.run_items(names, items, session, None, False, limit, root, stall)
            snapshot.restore()
            passed = {event["test"] for event in events if event.get("event") == "test" and event["outcome"] == "passed"}
            unstable.update(set(names) - passed)
        return unstable


def judge(events, status, planned):
    """把一次執行的事件換成變異結果。只有真的跑完才算存活。"""
    failure = next((event for event in events if event.get("event") == "mutant_failed"), None)
    if failure:
        return {"status": failure["status"], "detail": failure["detail"]}
    ran = [event for event in events if event.get("event") == "test"]
    for event in ran:
        if event["outcome"] in ("failed", "error"):
            return {"status": "killed", "killer": event["test"], "kind": event.get("kind", "exception"),
                    "detail": event.get("message", "")[:300], "ran": len(ran)}
    if status is None:
        return {"status": "timeout", "detail": f"after {len(ran)} tests", "ran": len(ran)}
    finished = any(event.get("event") in ("finished", "session") for event in events)
    if not finished and exit_code(status) == PLATFORM_FAILURE:
        return {"status": "environment_blocked", "detail": "the mutation worker itself failed; see its log", "ran": len(ran)}
    if not finished:
        # 測試程序被訊號中止或提前退出：對照組同一批測試能跑完，所以是變異造成的。
        return {"status": "killed", "killer": "", "kind": "crash", "detail": f"exit status {status}", "ran": len(ran)}
    if len(ran) < planned:
        return {"status": "environment_blocked", "detail": f"ran {len(ran)} of {planned}", "ran": len(ran)}
    return {"status": "survived", "ran": len(ran)}


def caught_without_help(row, names, run):
    """排在別的測試後面才失敗的，確認是變異造成的，不是前面的測試留下了什麼。

    ``run(測試, 是否放進變異)``。單獨跑也抓得到就算數；單獨跑抓不到時，同樣的順序在正常產品上必須全部通過。"""
    killer = row.get("killer")
    if row["status"] != "killed" or killer not in names or names[0] == killer:
        return True
    return (run([killer], True)["status"] == "killed"
            or run(names[:names.index(killer) + 1], False)["status"] == "survived")


def seen_twice(row, again):
    """程序中止時沒有測試可以對照。再跑一次仍然抓到才算數；只發生一次的，是環境當掉，不是測試抓到。"""
    if row.get("kind") != "crash":
        return row
    second = again()
    if second["status"] == "killed":
        return second
    return dict(row, status="unstable", kind="", detail=f"{row['detail']}, but not when run again")


def exit_code(status):
    """fork 回傳 wait 狀態、spawn 回傳結束碼；兩者都換成結束碼（訊號為負數）。"""
    if status is None or not CAN_FORK or status < 0 or status in (0, PLATFORM_FAILURE):
        return status
    return os.waitstatus_to_exitcode(status)


def session_events(events):
    """冷啟動模式一次回報整個 session，轉成逐測試事件。"""
    out = []
    for event in events:
        if event.get("event") == "session":
            if event["collect_errors"]:
                first = event["collect_errors"][0]
                out.append({"event": "test", "test": first[0], "outcome": "error", "kind": "exception",
                            "seconds": 0, "message": "collection: " + first[1]})
        out.append(event)
    return out


def run_cold(job, emit, repo, call):
    """每個變異都從頭匯入與收集：模組層級的變異、匯入時就建立 QApplication 的測試檔用這個。"""
    def once(mutant, names, stop, timeout, tag):
        root = Path(job["root"]) / tag
        payload = {"root": str(root), "files": sorted({name.split("::", 1)[0] for name in names}), "only": names,
                   "stop": stop, "mutant": mutant, "stream": True}
        events, status = call(lambda out: run_session(payload, out, repo), payload, timeout)
        shutil.rmtree(root, ignore_errors=True)
        return session_events(events), status

    wanted = list(job["tests"])
    events, status = once(None, wanted, False, max(120.0, 4 * sum(job["tests"].values()) + 90), "control")
    control = {event["test"]: event for event in events if event.get("event") == "test"}
    good = {name: row["seconds"] for name, row in control.items() if row["outcome"] == "passed"}
    startup = next((event["seconds"] for event in events if event.get("event") == "session"), 0.0)
    complete = any(event.get("event") == "session" for event in events)
    emit(event="control", tests={name: [row["outcome"], row["seconds"], row.get("message", "")]
                                 for name, row in control.items()},
         complete=complete, status=status,
         missing=[name for name in wanted if name not in control])
    killers = set()
    for mutant in job["mutants"]:
        names = [name for name in mutant["tests"] if name in good]
        if not names:
            if any(name in control for name in mutant["tests"]):
                emit(event="mutant", id=mutant["id"], status="no_tests")
            else:
                emit(event="mutant", id=mutant["id"], status="environment_blocked",
                     detail=f"the unmutated control run did not start these tests (status {status})")
            continue
        began = time.perf_counter()

        def measure(some, changed=True):
            limit = 6 * sum(good[name] for name in some) + 2 * startup + job.get("floor", 25.0)
            return judge(*once(mutant if changed else None, some, True, limit, mutant["id"]), len(some))
        for _round in range(4):
            row = seen_twice(measure(names), lambda: measure(names))
            if caught_without_help(row, names, measure):
                break
            names = [name for name in names if name != row["killer"]]
            row = dict(row, status="unstable")
        if row.get("killer"):
            killers.add(row["killer"])
        emit(event="mutant", id=mutant["id"], seconds=round(time.perf_counter() - began, 3), **row)
    unstable = set()
    names = [name for name in wanted if name in killers]
    if names:
        events, status = once(None, names, False, max(120.0, 6 * sum(good[name] for name in names) + 90), "recheck")
        passed = {event["test"] for event in events if event.get("event") == "test" and event["outcome"] == "passed"}
        unstable = set(names) - passed
    emit(event="unstable", tests=sorted(unstable))


def spawn_call(_function, payload, timeout):
    """沒有 fork 的平台：同一個 payload 交給新的 Python。"""
    folder = Path(payload["root"])
    folder.mkdir(parents=True, exist_ok=True)
    request, output = folder.parent / (folder.name + ".job.json"), folder.parent / (folder.name + ".out")
    request.write_text(json.dumps(payload), "utf-8")
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    with open(os.devnull, "wb") as sink:
        child = subprocess.Popen([sys.executable, str(HERE / "worker.py"), "--once", str(request), "--out", str(output)],
                                 stdout=sink, stderr=sink, cwd=os.getcwd(), creationflags=flags,
                                 start_new_session=os.name != "nt")
        try:
            status = child.wait(timeout + 15)
        except subprocess.TimeoutExpired:
            stop_tree(child)
            status = None
    events = []
    if output.exists():
        for line in output.read_bytes().splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                pass
    _unlink(request); _unlink(output)
    return events, status


def stop_tree(child):
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], capture_output=True)
    else:
        kill_group(child.pid)
    try:
        child.wait(10)
    except subprocess.TimeoutExpired:
        child.kill()


# ---- 主迴圈 ------------------------------------------------------------------

def run_job(job, emit, repo, forking):
    call = (lambda function, payload, timeout: fork_call(function, timeout)) if forking else spawn_call
    root = Path(job["root"])
    kind = job["kind"]
    if kind == "baseline":
        payload = dict(job, stream=False)
        events, status = call(lambda out: run_session(payload, out, repo), payload, job["timeout"])
        session = next((event for event in events if event.get("event") == "session"), None)
        emit(event="baseline", file=job["files"][0], status=status, timed_out=status is None, session=session)
    elif kind == "cold" or not forking:
        run_cold(job, emit, repo, call)
    elif kind == "hot":
        def serve(out):
            import pytest
            from plugin import MutantServer
            prepare_environment(root)
            os.chdir(repo)
            sys.argv = ["pytest"]
            pytest.main(pytest_arguments(job["files"]), plugins=[MutantServer(job, emit, ForkRuntime(repo))])
        _, status = fork_call(serve, job["timeout"])
        if status != 0:
            emit(event="worker_failed", status=status)
    else:
        raise ValueError(kind)
    shutil.rmtree(root, ignore_errors=True)


def main():
    arguments = sys.argv[1:]
    repo = Path(os.environ["TWOBYTEASR_MUTATION_REPO"])
    os.environ["PYTHONPATH"] = str(HERE / "site")
    if arguments[:1] == ["--once"]:
        payload = json.loads(Path(arguments[1]).read_text("utf-8"))
        sys.path.insert(0, str(repo))
        with open(arguments[3], "wb", buffering=0) as stream:
            try:
                run_session(payload, Emitter(stream), repo)
            except BaseException:
                traceback.print_exc()
                os._exit(PLATFORM_FAILURE)
            os._exit(0)
    die_with_parent()
    forking = CAN_FORK and "--spawn" not in arguments
    out = os.fdopen(os.dup(1), "wb", buffering=0)
    # pytest 與產品輸出不得混進事件管線。
    log = open(arguments[arguments.index("--log") + 1], "ab", buffering=0)
    os.dup2(log.fileno(), 1)
    os.dup2(log.fileno(), 2)
    emit = Emitter(out)
    if forking:
        preload()
    sys.path.insert(0, str(repo))
    os.chdir(repo)
    emit(event="ready", forking=forking)
    for line in sys.stdin.buffer:
        job = json.loads(line)
        try:
            run_job(job, emit, repo, forking)
        except BaseException as exc:
            traceback.print_exc()
            emit(event="worker_failed", detail=repr(exc)[:300])
        emit(event="done", job=job["job"])


if __name__ == "__main__":
    main()
