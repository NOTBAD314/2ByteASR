"""變異測試平台自己的測試：分類必須誠實，正式原始碼不能被碰。

用一個小型假倉庫真的跑一遍工作者程序，不碰產品程式碼。
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scripts.mutation_testing import campaign, gate, model, operators, sandbox, sentinels
from scripts.mutation_testing.pool import Pool

PRODUCT = '''LIMIT = 10


def cap(value):
    if value > LIMIT:
        return LIMIT
    return value


class Box:
    def add(self, a, b):
        total = a + b
        return total


def loop(count):
    i = 0
    while i < count:
        i += 1
    return i


def child():
    import subprocess, sys
    done = subprocess.run([sys.executable, "-c", "from twobyteasr import calc; print(calc.cap(50))"],
                          capture_output=True, text=True)
    return done.stdout.strip()


def leave(flag):
    import os
    if flag:
        os._exit(3)
    return 1
'''
TESTS = '''from twobyteasr import calc


def test_cap():
    assert calc.cap(50) == 10


def test_low():
    assert calc.cap(3) == 3


def test_add():
    assert calc.Box().add(2, 3) == 5


def test_loop():
    assert calc.loop(3) == 3


def test_child():
    assert calc.child() == "10"


def test_leave():
    assert calc.leave(False) == 1


def test_broken():
    assert calc.cap(3) == 4
'''
PATH = "twobyteasr/calc.py"


@pytest.fixture(scope="module")
def mini(tmp_path_factory):
    root = tmp_path_factory.mktemp("mini")
    (root / "twobyteasr").mkdir()
    (root / "tests").mkdir()
    (root / "twobyteasr" / "__init__.py").write_text("", "utf-8")
    (root / PATH).write_bytes(PRODUCT.encode("utf-8"))
    (root / "tests" / "test_calc.py").write_text(TESTS, "utf-8")
    return root


def mutant(name, old, new, *tests, text=None):
    start = PRODUCT.encode("utf-8").index(old.encode("utf-8"))
    line = PRODUCT[:start].count("\n") + 1
    return {"id": name, "qualname": name, "line": line, "tests": [f"tests/test_calc.py::{test}" for test in tests],
            "edits": [dict(path=PATH, start=start, end=start + len(old), old=text or old, new=new)]}


MUTANTS = [
    (mutant("wrong comparison", "value > LIMIT", "value < LIMIT", "test_cap"), "killed", "assert"),
    (mutant("boundary nobody checks", "value > LIMIT", "value >= LIMIT", "test_cap", "test_low"), "survived", None),
    (mutant("method", "a + b", "a - b", "test_add"), "killed", "assert"),
    (mutant("endless loop", "i += 1", "i += 0", "test_loop"), "timeout", None),
    (mutant("seen by a child process", "return LIMIT", "return 11", "test_child"), "killed", "assert"),
    (mutant("process dies", "if flag:", "if not flag:", "test_leave"), "killed", "crash"),
    (mutant("same bytecode", "i += 1", "i += (1)", "test_loop"), "equivalent", None),
    (mutant("does not compile", "i += 1", "i += ", "test_loop"), "compile_error", None),
    (mutant("source moved on", "i += 1", "i += 2", "test_loop", text="i += 7"), "invalid", None),
    (mutant("only a broken test", "value > LIMIT", "value < LIMIT", "test_broken"), "not a kill", None),
]


def run_worker(mini, kind, spawn):
    names = sorted({name for row, _, _ in MUTANTS for name in row["tests"]})
    job = {"job": 1, "kind": kind, "files": ["tests/test_calc.py"], "tests": {name: 0.05 for name in names},
           "timeout": 300, "floor": 6.0, "mutants": [row for row, _, _ in MUTANTS]}
    results = {}
    Pool([mini], 1, spawn=spawn).run([job], lambda _job, event: results.__setitem__(event.get("id"), event))
    return results


MODES = [pytest.param("cold", True, id="spawn")]
if hasattr(os, "fork"):
    MODES += [pytest.param("hot", False, id="fork"), pytest.param("cold", False, id="fork-cold")]


@pytest.mark.parametrize("kind, spawn", MODES)
def test_every_outcome_gets_its_own_name(mini, kind, spawn):
    results = run_worker(mini, kind, spawn)
    for row, status, how in MUTANTS:
        event = results[row["id"]]
        if status == "not a kill":  # 未變異時就失敗的測試沒有資格殺死變異
            assert event["status"] in ("no_tests", "unstable"), row["id"]
            continue
        assert event["status"] == status, (row["id"], event)
        if how:
            assert event["kind"] == how, (row["id"], event)
    assert (mini / PATH).read_bytes() == PRODUCT.encode("utf-8")


@pytest.mark.parametrize("kind, spawn", MODES)
def test_a_process_that_dies_only_once_is_not_a_kill(mini, tmp_path, kind, spawn):
    """測試程序偶爾自己當掉。重跑就好了的，不能算成測試抓到了錯誤。"""
    mark = str(tmp_path / "died")
    row = mutant("dies by chance", "if flag:", f"if not os.path.exists({mark!r}) and not open({mark!r}, 'w').close():", "test_leave")
    job = {"job": 1, "kind": kind, "files": ["tests/test_calc.py"], "tests": {row["tests"][0]: 0.05}, "timeout": 300, "floor": 6.0,
           "mutants": [row]}
    results = {}
    Pool([mini], 1, spawn=spawn).run([job], lambda _job, event: results.__setitem__(event.get("id"), event))
    assert os.path.exists(mark) and results[row["id"]]["status"] == "unstable", results


NEIGHBOURS = '''from twobyteasr import calc


def test_expects_a_clean_start():
    assert not hasattr(calc, "left_behind")


def test_leaves_something_behind():
    calc.left_behind = True
'''


@pytest.mark.parametrize("kind, spawn", MODES)
def test_failing_because_of_the_test_before_it_is_not_a_kill(mini, kind, spawn):
    """前面的測試留下狀態，後面的測試才失敗：和變異無關，要改看其他測試。"""
    (mini / "tests" / "test_neighbours.py").write_text(NEIGHBOURS, "utf-8")
    tidy, messy = (f"tests/test_neighbours.py::test_{name}" for name in ("expects_a_clean_start", "leaves_something_behind"))
    missed = mutant("boundary nobody checks", "value > LIMIT", "value >= LIMIT", "test_low")
    caught = mutant("wrong comparison", "value > LIMIT", "value < LIMIT", "test_cap")
    missed["tests"], caught["tests"] = [messy, tidy, *missed["tests"]], [messy, tidy, *caught["tests"]]
    job = {"job": 1, "kind": kind, "files": ["tests/test_calc.py", "tests/test_neighbours.py"], "timeout": 300, "floor": 6.0,
           "tests": {name: 0.05 for name in (tidy, messy, *missed["tests"][2:], *caught["tests"][2:])}, "mutants": [missed, caught]}
    results = {}
    Pool([mini], 1, spawn=spawn).run([job], lambda _job, event: results.__setitem__(event.get("id"), event))
    assert results[missed["id"]]["status"] == "survived", results
    assert (results[caught["id"]]["status"], results[caught["id"]]["killer"]) == ("killed", caught["tests"][2]), results


@pytest.mark.skipif(not hasattr(os, "fork"), reason="熱替換需要 fork")
def test_one_stuck_test_is_noticed_without_waiting_for_the_time_of_all(mini):
    """選了上百個測試時，卡在其中一個不必等所有測試的時間加總。"""
    row = mutant("endless loop", "i += 1", "i += 0", "test_loop", "test_cap", "test_low", "test_add")
    job = {"job": 1, "kind": "hot", "files": ["tests/test_calc.py"], "timeout": 300, "floor": 2.0, "mutants": [row],
           "tests": {name: 1.0 for name in row["tests"]}}
    results, began = {}, time.monotonic()
    Pool([mini], 1).run([job], lambda _job, event: results.__setitem__(event.get("id"), event))
    assert results["endless loop"]["status"] == "timeout" and results["endless loop"]["seconds"] < 12, "總上限是 22 秒"
    assert time.monotonic() - began < 60


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="只有 Linux 由核心代為收尾")
def test_workers_go_away_when_the_command_is_killed(mini, tmp_path):
    code = ("import sys, time; from pathlib import Path; sys.path.insert(0, sys.argv[1])\n"
            "from scripts.mutation_testing.pool import Pool\n"
            "job = {'job': 1, 'kind': 'hot', 'files': ['tests/test_calc.py'], 'tests': {'tests/test_calc.py::test_loop': 60.0},\n"
            "       'timeout': 300, 'mutants': [%r]}\n"
            "Pool([Path(sys.argv[2])], 1).run([job], lambda _job, event: print('event', flush=True))\n"
            % mutant("endless loop", "i += 1", "i += 0", "test_loop"))
    parent = subprocess.Popen([sys.executable, "-c", code, str(Path(__file__).resolve().parents[1]), str(mini)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def workers():
        found = []
        for entry in Path("/proc").iterdir():
            try:
                if entry.name.isdigit() and str(mini) in (entry / "cmdline").read_text("utf-8", "replace") and int(entry.name) != parent.pid:
                    found.append(int(entry.name))
            except OSError:
                pass
        return found

    def until(condition, seconds=60):
        end = time.monotonic() + seconds
        while not condition() and time.monotonic() < end:
            time.sleep(.2)
        return condition()
    try:
        assert until(lambda: len(workers()) >= 3), "工作程序、測試服務與正在跑的變異"
    finally:
        parent.kill()
        parent.wait(10)
    assert until(lambda: not workers(), 15), workers()


def test_a_failing_worker_is_never_a_kill(mini, monkeypatch):
    """工作者起不來時要報錯，不能留下任何「殺死」。"""
    monkeypatch.setenv("PYTHONHOME", str(mini / "nowhere"))
    with pytest.raises(RuntimeError):
        run_worker(mini, "cold", True)


# ---- 變異器 -----------------------------------------------------------------

EDITOR = '''
def split(clip, point_ms, locked, store):
    """Doc."""
    if clip.track in locked:
        raise ValueError("locked")
    if point_ms <= clip.start_ms or point_ms >= clip.end_ms:
        return None
    left = dict(id=clip.id, start_ms=clip.start_ms, end_ms=point_ms)
    right = dict(id=clip.new_id, start_ms=point_ms, end_ms=clip.end_ms)
    store.save(left)
    store.save(right)
    return left, right


def attach(ids, texts):
    return dict(zip(ids, texts))


def gain(db): return 10 ** (db / 20)
'''


def test_mutants_compile_differ_and_carry_the_text_they_replace():
    source = EDITOR.encode("utf-8")
    found = operators.generate("twobyteasr/x.py", source)
    assert len({item.ident for item in found}) == len(found)
    for item in found:
        changed = model.apply_edits(source, item.edits)
        assert changed != source
        compile(changed, "x.py", "exec")
    kinds = {item.category for item in found}
    assert {"lock_check", "boundary", "skip_save", "early_return", "id_mapping", "time_shift", "condition_inverted"} <= kinds


def test_a_mutant_keeps_its_id_when_lines_move():
    before = operators.generate("twobyteasr/x.py", EDITOR.encode("utf-8"))
    after = operators.generate("twobyteasr/x.py", ("import os\n\n\n" + EDITOR).encode("utf-8"))
    windows = operators.generate("twobyteasr/x.py", EDITOR.replace("\n", "\r\n").encode("utf-8"))
    assert [item.ident for item in before] == [item.ident for item in after]
    assert len(windows) == len(before)
    assert all(b.line == a.line - 3 for a, b in zip(after, before))


def test_diagnostics_are_not_worth_a_mutant():
    source = b"""def save(trace, telemetry, box):
    trace.counters['hits'] = 1
    trace.counters['hits'] += 1
    telemetry.record('saved', box.size + 1)
    box.saved = True
"""
    found = [item for item in operators.generate("twobyteasr/x.py", source) if item.operator != "function_returns_none"]
    assert [item.line for item in found] == [5]


def test_the_public_name_list_is_not_worth_a_mutant():
    source = b'__all__ = ["save", "load", "undo"]\nFIELDS = ["start", "end", "text"]\n'
    assert {item.line for item in operators.generate("twobyteasr/x.py", source)} == {2}


def test_an_edit_refuses_text_it_does_not_recognise():
    with pytest.raises(ValueError):
        model.apply_edits(b"alpha beta", [model.Edit("x.py", 0, 5, "gamma", "delta")])


# ---- 隔離 -------------------------------------------------------------------

def test_the_guard_notices_a_changed_source(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("x = 1\n", "utf-8")
    monkeypatch.setattr(sandbox, "REPO", tmp_path)
    with sandbox.IntegrityGuard([], ["a.py"]) as guard:
        pass
    assert guard.clean
    with pytest.raises(RuntimeError):
        with sandbox.IntegrityGuard([], ["a.py"]):
            (tmp_path / "a.py").write_text("x = 2\n", "utf-8")


def test_a_long_run_survives_someone_writing_tests(tmp_path, monkeypatch):
    (tmp_path / "tests").mkdir()
    test = tmp_path / "tests" / "test_a.py"
    test.write_text("x = 1\n", "utf-8")
    monkeypatch.setattr(sandbox, "REPO", tmp_path)
    with sandbox.IntegrityGuard([], ["tests/test_a.py"]) as guard:
        test.write_text("x = 2\n", "utf-8")
    assert guard.clean and guard.edited_tests == ["tests/test_a.py"]


def _baseline(tmp_path):
    from scripts.mutation_testing.impact import ImpactMap
    impact = ImpactMap(tmp_path / "impact.sqlite")

    def record(file, round_name, outcomes, path="twobyteasr/a.py"):
        tests = {f"{file}::{name}": {"outcome": outcome, "seconds": 0.1, "counts": {}} for name, outcome in outcomes.items()}
        session = {"exit": 0, "seconds": 1, "collect_errors": [], "tests": tests,
                   "coverage": {path: {"lines": {"3": [name for name in tests]}}}}
        impact.record(round_name, {"file": file, "session": session if outcomes else None, "status": 0}, "lines")
    return impact, record


def test_only_tests_that_passed_every_time_they_ran_can_kill(tmp_path):
    impact, record = _baseline(tmp_path)
    record("tests/test_a.py", "r1", {"test_good": "passed", "test_moody": "passed"})
    record("tests/test_a.py", "r2", {"test_good": "passed", "test_moody": "failed"})
    record("tests/test_b.py", "r1", {"test_crashes_later": "passed"})
    record("tests/test_b.py", "r2", {})
    record("tests/test_c.py", "r1", {"test_second_round_still_running": "passed"})
    assert sorted(impact.stable_tests()) == [
        "tests/test_a.py::test_good", "tests/test_c.py::test_second_round_still_running"]


def test_a_changed_product_file_only_remeasures_the_tests_that_reach_it(tmp_path):
    impact, record = _baseline(tmp_path)
    record("tests/test_a.py", "r1", {"test_one": "passed"}, "twobyteasr/a.py")
    record("tests/test_b.py", "r1", {"test_two": "passed"}, "twobyteasr/b.py")
    impact.remember_sources({"twobyteasr/a.py": "1", "twobyteasr/b.py": "1"})
    assert impact.outdated({"twobyteasr/a.py": "2", "twobyteasr/b.py": "1", "twobyteasr/new.py": "1"}) == ["twobyteasr/a.py"]
    assert impact.lines_for("twobyteasr/a.py")
    impact.forget(impact.touching(["twobyteasr/a.py"]))
    assert impact.done("r1") == {"tests/test_b.py"}
    assert impact.lines_for("twobyteasr/a.py") == {}
    assert impact.lines_for("twobyteasr/b.py") == {3: {"tests/test_b.py::test_two"}}


def test_failed_skipped_and_crashed_files_are_measured_again(tmp_path):
    impact, record = _baseline(tmp_path)
    record("tests/test_a.py", "r1", {"test_one": "passed", "test_known": "xfailed"})
    record("tests/test_b.py", "r1", {"test_two": "failed"})
    record("tests/test_c.py", "r1", {"test_three": "skipped"})
    record("tests/test_d.py", "r1", {})
    assert impact.not_passing("r1") == ["tests/test_b.py", "tests/test_c.py", "tests/test_d.py"]


def test_outside_connections_are_refused_and_named(monkeypatch):
    import http.server
    import threading
    import urllib.error
    import urllib.request
    from scripts.mutation_testing.offline import OfflineProxy
    proxy = OfflineProxy()
    own = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
    threading.Thread(target=own.serve_forever, daemon=True).start()
    try:
        for name, value in proxy.environment().items():
            monkeypatch.setenv(name, value)
        for address in ("https://example.invalid/a?secret=1", "http://example.invalid/b", "https://other.invalid/"):
            with pytest.raises((urllib.error.URLError, OSError)):
                urllib.request.urlopen(address, timeout=5)
        assert urllib.request.urlopen("http://127.0.0.1:%d/" % own.server_address[1], timeout=5).status == 200
        assert proxy.take() == {"example.invalid": 2, "other.invalid": 1}
        assert proxy.take() == {}
    finally:
        own.shutdown()
        own.server_close()
        proxy.close()


def test_counting_checks_does_not_look_at_the_compared_objects(tmp_path):
    """有些產品物件被完整讀取後就換一條路走；平台只能數斷言，不能把比較的物件轉成文字。"""
    import subprocess
    import sys
    (tmp_path / "test_watched.py").write_text("""
class Shy:
    looked = 0
    def __repr__(self):
        Shy.looked += 1
        return "shy"

def test_a():
    shy = Shy()
    assert shy == shy
    assert shy is not None, "message"
    assert Shy.looked == 0
""", "utf-8")
    code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import pytest; from plugin import Recorder; from worker import pytest_arguments;"
            "recorder = Recorder(); pytest.main(pytest_arguments(['test_watched.py']), plugins=[recorder]);"
            "print('RESULT' + json.dumps(recorder.tests))")
    folder = str(sandbox.REPO / "scripts" / "mutation_testing")
    out = subprocess.run([sys.executable, "-c", code, folder], cwd=tmp_path, capture_output=True, text=True, timeout=60).stdout
    row = json.loads(out.split("RESULT", 1)[1])["test_watched.py::test_a"]
    assert (row["outcome"], row["counts"]) == ("passed", {"assert": 3})


def test_a_worker_never_starts_with_other_platform_code(tmp_path, monkeypatch):
    from scripts.mutation_testing import pool
    worker = pool.Worker(tmp_path, 0, "python-must-not-start", False)
    monkeypatch.setattr(pool, "platform_code", lambda: {"worker.py": b"edited meanwhile"})
    with pytest.raises(RuntimeError, match="changed while it was running"):
        worker.start()


def test_a_folder_without_the_marker_is_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "WORK", tmp_path)
    precious = tmp_path / "sandboxes" / "copy0" / "mine.txt"
    precious.parent.mkdir(parents=True)
    precious.write_text("keep", "utf-8")
    with pytest.raises(RuntimeError):
        sandbox.make_sandbox(0, [])
    assert precious.read_text("utf-8") == "keep"


def test_a_judged_mutant_is_neither_caught_nor_a_gap(tmp_path, monkeypatch):
    from scripts.mutation_testing import campaign, report
    monkeypatch.setattr(report, "JUDGED", tmp_path / "judged.json")
    chosen = list(operators.generate("twobyteasr/x.py", EDITOR.encode("utf-8")))[:3]
    store = campaign.Store(tmp_path / "campaign.sqlite")
    store.save_mutants([(item, float(n)) for n, item in enumerate(chosen)], {"twobyteasr/x.py": "0"})
    for item, status in zip(chosen, ("survived", "survived", "killed")):
        store.db.execute("INSERT INTO results(id, status) VALUES(?, ?)", (item.ident, status))
    report.judge([chosen[0], chosen[2]], "另一層以同樣理由拒絕")
    assert [row["status"] for row in report.collect(store)] == ["equivalent", "survived", "killed"]


# ---- 必殺清單 ----------------------------------------------------------------

def test_a_rewritten_statement_is_reported_as_stale(tmp_path):
    (tmp_path / "twobyteasr").mkdir()
    target = tmp_path / "twobyteasr" / "x.py"
    target.write_bytes(EDITOR.encode("utf-8"))
    chosen = next(item for item in operators.generate("twobyteasr/x.py", EDITOR.encode("utf-8")) if item.category == "lock_check")
    row = {"id": chosen.ident, "path": "twobyteasr/x.py", "qualname": "split", "operator": chosen.operator,
           "old": "a", "new": "b", "tests": {"tests/test_x.py::test_locked": 0.1}}
    assert sentinels.locate([row], tmp_path)[0].mutant is not None
    target.write_bytes(EDITOR.replace("if clip.track in locked:", "if locked.holds(clip):").encode("utf-8"))
    entry, = sentinels.locate([row], tmp_path)
    assert entry.mutant is None and entry.problem


@pytest.mark.parametrize("status, code_list", [
    (model.KILLED, None), (model.SURVIVED, "failed"), (model.TIMEOUT, "failed"), (model.UNSTABLE, "failed"),
    (model.NO_COVERAGE, "failed"), (model.ENVIRONMENT, "blocked"), (model.COMPILE_ERROR, "blocked"),
    (model.EQUIVALENT, "stale")])
def test_the_gate_accepts_nothing_but_a_kill(status, code_list):
    entry = sentinels.Entry("one", "one", [PATH], {"tests/test_x.py::test_a": 1.0}, object())
    failed, blocked, stale = gate.judge([entry], {"one": {"status": status, "detail": ""}}, lambda *_: None)
    lists = {"failed": failed, "blocked": blocked, "stale": stale}
    assert [name for name, rows in lists.items() if rows] == ([code_list] if code_list else [])


def test_only_what_is_caught_every_time_enters_the_list():
    """第一個候選抓不到、第二個只抓到一次：都要換掉；換上來的也要確認過才收。"""
    order = ["never", "sometimes", "always", "late", "spare"]
    runs = []

    def choose(refused):
        return [{"id": name} for name in order if name not in refused][:2]

    def run(items):
        names = {item["id"] for item in items}
        runs.append(names)
        return names - {"never"} - ({"sometimes"} if sum("sometimes" in seen for seen in runs) > 1 else set())

    listed, refused = sentinels.proven(choose, run)
    assert [item["id"] for item in listed] == ["always", "late"] and refused == {"never", "sometimes"}
    assert all(sum(name in seen for seen in runs) == 2 for name in ("always", "late"))


def test_committed_lists_still_match_the_source():
    """歷史事故必須都對得上目前的原始碼；自動挑出的清單容許少量失效，等下次更新。"""
    history = sentinels.locate_historical()
    assert len({entry.name for entry in history}) == len(history) >= 9
    for entry in history:
        assert entry.mutant is not None, f"{entry.name}: {entry.problem}"
        for path in entry.paths:
            source = (sandbox.REPO / path).read_bytes()
            compile(model.apply_edits(source, [edit for edit in entry.mutant.edits if edit.path == path]), path, "exec")


def test_known_defects_name_a_test_that_exists():
    for row in sentinels.still_in_product():
        file, name = row["test"].split("::")
        assert f"def {name}(" in (sandbox.REPO / file).read_text("utf-8")
        assert all((sandbox.REPO / path).is_file() for path in row["paths"])


def test_a_kill_is_kept_until_its_source_or_its_killer_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(campaign, "REPO", tmp_path)
    for name in ("product.py", "test_a.py", "test_b.py"):
        (tmp_path / name).write_text("one\n", "utf-8")
    store = campaign.Store(tmp_path / "store.sqlite")
    source = campaign.file_digest("product.py")
    store.put("s", "killed", model.KILLED, source + ":list", killer="test_a.py::test_x")
    store.put("s", "survived", model.SURVIVED, source + ":list")
    killed, survived = store.result("killed"), store.result("survived")
    (tmp_path / "test_b.py").write_text("another test\n", "utf-8")
    assert campaign.still_killed(killed, source, {})
    assert not campaign.still_killed(survived, source, {})
    (tmp_path / "product.py").write_text("two\n", "utf-8")
    assert not campaign.still_killed(killed, campaign.file_digest("product.py"), {})
    (tmp_path / "test_a.py").write_text("changed\n", "utf-8")
    assert not campaign.still_killed(killed, source, {})
    (tmp_path / "test_a.py").unlink()
    assert not campaign.still_killed(killed, source, {})


def test_the_same_question_always_gets_the_same_sample(monkeypatch):
    paths = ["twobyteasr/timeline/easing.py", "twobyteasr/timeline/clip_time_mapper.py"]
    first, _ = campaign.universe(paths)
    again, _ = campaign.universe(list(reversed(paths)))
    assert [item.ident for item, _ in first] == [item.ident for item, _ in again]
    assert {item.path for item, _ in first[:10]} == set(paths)


def test_help_works_without_the_test_environment():
    done = subprocess.run([sys.executable, "-m", "scripts.mutation_testing", "gate", "--help"], cwd=Path(sandbox.REPO),
                          capture_output=True, env=dict(os.environ, PYTHONUTF8="1"))
    assert done.returncode == 0 and b"--changed" in done.stdout


# ---- 沒有通過的測試是哪一種 ---------------------------------------------------------------


@pytest.mark.parametrize("message, cause", [
    ("FileNotFoundError: [Errno 2] No such file or directory: '/r/sandboxes/copy1/tests/fixtures/gone.json'", "missing_material"),
    ("FileNotFoundError: [Errno 2] No such file or directory: 'powershell.exe'", "environment"),
    ("FileNotFoundError: FFprobe missing: /r/ffprobe.exe", "environment"),
    ("ModuleNotFoundError: No module named 'torch'", "environment"),
    ("ModuleNotFoundError: No module named 'twobyteasr.old_name'", "outdated"),
    ("AttributeError: 'types.SimpleNamespace' object has no attribute 'timeout_policy'", "outdated"),
    ("TypeError: fake() got an unexpected keyword argument 'refresh'", "outdated"),
    ("AttributeError: 'NoneType' object has no attribute 'text'", "other"),
    ("AssertionError: assert 1 == 2", "wrong_result"), ("ValueError: 轨道已锁定", "other")])
def test_why_a_test_does_not_pass(message, cause):
    from scripts.mutation_testing import audit
    assert audit.cause_of(message, sandbox.REPO) == cause


def test_try_lists_what_the_given_tests_miss(capsys):
    from scripts.mutation_testing import cli
    path = "twobyteasr/timeline/studio_selection.py"
    lines = (sandbox.REPO / path).read_text("utf-8").splitlines()
    line = next(number for number, text in enumerate(lines, 1) if text.lstrip().startswith("if media=='subtitle':return selection"))
    assert cli.main(["try", path, "--lines", f"{line}-{line}", "--workers", "1", "--sandbox", "9",
                     "--tests", "tests/test_a_click_takes_the_whole_linked_clip.py::test_clips_deleted_meanwhile_are_forgotten"]) == 0
    shown = capsys.readouterr().out.splitlines()
    counts = json.loads(shown[-1])
    assert counts.get("survived", 0) == sum(row.startswith("survived ") for row in shown) > 0


def test_a_slow_command_still_ends_with_its_result(capsys, monkeypatch):
    from types import SimpleNamespace
    from scripts.mutation_testing import cli
    clock = iter(range(0, 1000, 66))
    monkeypatch.setattr(cli.time, "monotonic", lambda: next(clock))
    command = SimpleNamespace(function=lambda _args: cli.say(json.dumps({"survived": 2})) or 0)
    monkeypatch.setattr(cli, "build_parser", lambda: SimpleNamespace(parse_args=lambda _argv: command))
    assert cli.main([]) == 0
    shown = capsys.readouterr()
    assert json.loads(shown.out.splitlines()[-1]) == {"survived": 2} and shown.err.strip().endswith("s")
