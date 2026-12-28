"""背景程序（整理字幕資料的、跑辨識模型的）：答案一定是這次要求的；壞掉、卡住、取消之後不留下程序，下一次照樣能用。每個案例都真的開程序。"""
import json
import os
import pickle
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
import pytest

from twobyteasr.projects import frozen_json_text
from twobyteasr.projects.studio_revisions import FrozenBlob
from twobyteasr.recognition import resident_worker as models
from twobyteasr.system.resident_worker import ResidentWorker

JOB = "twobyteasr.projects.frozen_json_text:encode_blobs"


def request(number, size=3):
    import marshal
    return False, [(marshal.dumps({"n": number, "rows": list(range(size)), "字": "幕"}, 2), None)]


class Trouble:
    """送進背景程序後才會發作的內容。"""
    def __init__(self, what):
        self.what = what

    def __reduce__(self):
        return {"crash": (os._exit, (3,)), "hang": (time.sleep, (60,)), "slow": (time.sleep, (0.6,)), "bad": (int, ("x",))}[self.what]


def wait_gone(pid, seconds=8):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE:
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def worker():
    one = ResidentWorker("test-worker")
    yield one
    one.close()


# ---------------------------------------------------------------- 整理資料的背景程序

def test_one_program_does_all_the_work_and_gives_the_same_text(worker):
    pids = set()
    for number in (1, 2, 200_000):
        ask = request(number, 1 if number < 10 else 400_000)                      # 最後一個有好幾 MB
        assert worker.call(JOB, ask) == frozen_json_text.encode_blobs(ask)
        pids.add(worker._process.pid)
    assert len(pids) == 1 and worker.calls == 3 and worker.failures == [] and worker.last_ms > 0
    worker.close()
    assert wait_gone(pids.pop()) and worker.call(JOB, request(1)) is None


@pytest.mark.parametrize("job, payload, stays", [
    ("twobyteasr.projects.frozen_json_text:no_such_name", (), True), ("twobyteasr.no_such_module:run", (), True), ("os:getcwd", (), True), ("json:dumps", {}, True), ("nothing", (), True),
    (JOB, "not a request", True), (JOB, Trouble("crash"), False), (JOB, Trouble("bad"), False),
    pytest.param(JOB, lambda: None, None, marks=pytest.mark.xfail(strict=True, reason="已知缺陷：內容無法打包時丟出 PicklingError，而不是回報沒做成"))])
def test_after_a_failed_job_the_next_one_still_works(worker, job, payload, stays):
    assert worker.call(JOB, request(1)) is not None
    before = worker._process.pid
    assert worker.call(job, payload) is None
    assert len(worker.failures) == 1 and worker.failures[0].startswith(job) and worker.calls == 1
    assert worker.call(JOB, request(5)) == frozen_json_text.encode_blobs(request(5))
    assert stays is None or (worker._process.pid == before) is stays
    if worker._process.pid != before:
        assert wait_gone(before)


@pytest.mark.parametrize("how", ["time runs out", "cancelled"])
def test_a_stuck_job_is_ended(worker, monkeypatch, how):
    assert worker.call(JOB, request(1)) is not None
    before, started = worker._process.pid, time.monotonic()
    if how == "cancelled":
        assert worker.call(JOB, Trouble("hang"), cancel_check=lambda: time.monotonic() > started + 0.3) is None
        assert worker.failures == []
    else:
        monkeypatch.setattr(worker, "CALL_TIMEOUT_S", 0.3)
        assert worker.call(JOB, Trouble("hang")) is None
        monkeypatch.undo()
        assert len(worker.failures) == 1
    assert time.monotonic() - started < 10 and wait_gone(before)
    assert worker.call(JOB, request(6), cancel_check=lambda: False) == frozen_json_text.encode_blobs(request(6))


def test_someone_in_a_hurry_does_not_wait_and_everyone_gets_their_own_answer(worker):
    assert worker.call(JOB, request(1)) is not None
    slow = threading.Thread(target=lambda: worker.call(JOB, Trouble("slow")))
    slow.start()
    until = time.monotonic() + 5
    while not worker._lock.locked() and time.monotonic() < until:
        time.sleep(0.001)
    started = time.monotonic()
    assert worker.call(JOB, request(2), wait=False) is None and time.monotonic() - started < 0.3
    assert worker.call(JOB, request(2), discard_if=lambda: True) is None and time.monotonic() - started < 0.4
    found = {}
    callers = [threading.Thread(target=lambda number=number: found.update({number: worker.call(JOB, request(number))})) for number in range(10, 22)]
    [caller.start() for caller in callers]
    [caller.join(30) for caller in callers]
    slow.join(10)
    assert found == {number: frozen_json_text.encode_blobs(request(number)) for number in range(10, 22)}
    assert worker.call(JOB, request(3), wait=False) == frozen_json_text.encode_blobs(request(3))


def test_closing_while_a_job_runs_does_not_wait_for_it(worker):
    assert worker.call(JOB, request(1)) is not None
    pid, answers = worker._process.pid, []
    busy = threading.Thread(target=lambda: answers.append(worker.call(JOB, Trouble("hang"))))
    busy.start()
    time.sleep(0.2)
    started = time.monotonic()
    worker.close()
    assert time.monotonic() - started < 2
    busy.join(10)
    assert answers == [None] and wait_gone(pid)


def test_the_request_can_be_read_back_as_it_was_sent():
    data, plain = request(4)[1][0]
    assert pickle.loads(pickle.dumps(FrozenBlob(data, plain))) == FrozenBlob(data, plain)


# ---------------------------------------------------------------- 跑辨識模型的程序

MODEL = r"""
import json, os, sys, time
sys.path.append({root!r})
arguments = sys.argv
def value(name):
    return sys.argv[sys.argv.index(name) + 1]
def run(weights):
    weights.acquire("same", object)
    asked = value("--output")
    what, name = asked.split(":", 1)
    resident = "--resident" in arguments
    log = value("--log")
    with open(log, "a", encoding="utf-8") as out:
        out.write(json.dumps([name, os.getpid(), resident]) + "\n")
    if what == "many":
        for number in range(700):
            print(f"{{name}} 第{{number}}行", flush=number % 50 == 0)
        print("錯誤輸出 " + name, file=sys.stderr, flush=True)
    elif what == "fail":
        raise SystemExit("模型讀不進來")
    elif what == "die" and resident:
        os._exit(9)
    elif what == "noise" and resident:
        print("[2BYTEASR_RESIDENT_V1] not json", flush=True)
        time.sleep(30)
    elif what == "hang":
        print("開始", flush=True)
        time.sleep(60)
    print("完成 " + name, flush=True)
if {speaks} and "--resident" in arguments:
    from twobyteasr.recognition.resident_protocol import serve
    serve(run)
else:
    class Weights:
        def acquire(self, key, loader):
            return loader()
    run(Weights())
"""


class Lab:
    def __init__(self, folder, monkeypatch):
        self.folder, self.log = folder, folder / "log.jsonl"
        monkeypatch.setenv("TWOBYTEASR_TEST_ROOT", str(folder))
        monkeypatch.delenv("HF_MODULES_CACHE", raising=False)
        self.environment = dict(os.environ)

    def script(self, name="qwen_asr_worker.py", *, speaks=True):
        path = self.folder / name
        path.write_text(MODEL.format(root=str(Path(__file__).resolve().parents[1]), speaks=speaks), "utf-8")
        return path

    def ask(self, what, *, script=None, model="same", merged=False, **options):
        command = [sys.executable, "-X", "utf8", "-B", str(script or self.script()), "--output", what, "--model", model, "--device", "cpu", "--log", str(self.log)]
        return models.open_request(command, environment=self.environment, merged=merged, **options)

    def runs(self):
        return [json.loads(line) for line in self.log.read_text("utf-8").splitlines()]


def finish(ticket):
    lines = {}
    readers = [threading.Thread(target=lambda name=name: lines.update({name: [line.rstrip("\n") for line in getattr(ticket, name)]})) for name in ("stdout", "stderr")]
    [reader.start() for reader in readers]
    code = ticket.wait(30)
    [reader.join(10) for reader in readers]
    assert ticket.poll() == code
    return code, lines["stdout"], lines["stderr"]


def helpers_still_running():
    """還活著的輔助程式。已經結束、只是還沒被收走的（別的測試留下的也算）讀不到名稱，它不是還在執行。"""
    found = []
    for child in psutil.Process().children(recursive=True):
        try:
            command = " ".join(child.cmdline())
        except psutil.NoSuchProcess:
            continue
        found += [command] if any(name in command for name in models.SCRIPTS) else []
    return found


@pytest.fixture
def lab(tmp_path, monkeypatch):
    models.close_workers()
    yield Lab(tmp_path, monkeypatch)
    models.close_workers()
    assert not helpers_still_running()


@pytest.mark.parametrize("name", list(models.SCRIPTS))
def test_a_loaded_model_is_used_again_and_each_task_sees_only_its_own_lines(lab, name):
    script = lab.script(name)
    for number in range(3):
        code, out, err = finish(lab.ask(f"many:任務{number}", script=script))
        assert code == 0 and out == [f"任務{number} 第{row}行" for row in range(700)] + [f"完成 任務{number}"] and err == [f"錯誤輸出 任務{number}"]
    runs = lab.runs()
    assert len(runs) == 3 and len({pid for _, pid, _ in runs}) == 1 and all(resident for _, _, resident in runs)
    models.close_workers()
    assert wait_gone(runs[0][1])


def test_both_outputs_can_be_read_as_one(lab):
    ticket = lab.ask("many:合併", merged=True)
    assert ticket.stderr is ticket.stdout
    lines = [line.rstrip("\n") for line in ticket.stdout]
    assert ticket.wait(10) == 0 and sorted(lines) == sorted([*(f"合併 第{row}行" for row in range(700)), "完成 合併", "錯誤輸出 合併"])


def test_another_model_replaces_the_one_in_memory(lab):
    assert finish(lab.ask("ok:一", model="甲"))[0] == 0
    assert finish(lab.ask("ok:二", model="乙"))[0] == 0
    first, second = [pid for _, pid, _ in lab.runs()]
    assert first != second and wait_gone(first) and psutil.pid_exists(second)


def test_a_failed_task_says_so_and_the_next_one_starts_clean(lab):
    code, out, err = finish(lab.ask("fail:壞"))
    assert code == 1 and out == [] and any("模型讀不進來" in line for line in err)
    assert finish(lab.ask("ok:好"))[:2] == (0, ["完成 好"])
    (_, bad, _), (_, good, _) = lab.runs()
    assert bad != good and wait_gone(bad)


@pytest.mark.parametrize("what", ["die", "noise"])
def test_a_program_that_breaks_is_replaced_and_the_task_still_finishes(lab, what):
    code, out, _ = finish(lab.ask(f"{what}:中斷"))
    assert code == 0 and out == ["完成 中斷"]
    assert [resident for _, _, resident in lab.runs()] == [True, False]
    assert wait_gone(lab.runs()[0][1]) and wait_gone(lab.runs()[1][1])                   # 單次執行的那個做完就結束
    assert finish(lab.ask("ok:下一個"))[:2] == (0, ["完成 下一個"])


def test_an_older_program_that_cannot_stay_loaded_still_works(lab):
    script = lab.script(speaks=False)
    script.write_text(script.read_text("utf-8").replace('arguments = sys.argv', 'arguments = sys.argv\nif "--resident" in arguments: raise SystemExit(2)'), "utf-8")
    for number in range(2):
        assert finish(lab.ask(f"ok:{number}", script=script))[:2] == (0, [f"完成 {number}"])
    assert [resident for _, _, resident in lab.runs()] == [False, False]
    assert finish(lab.ask("fail:x", script=script))[0] == 1


@pytest.mark.parametrize("how", ["cancel_request", "kill", "close"])
def test_cancelling_ends_the_program_and_never_reports_success(lab, how):
    ticket = lab.ask("hang:長")
    assert ticket.stdout.readline().strip() == "開始" and ticket.poll() is None
    with pytest.raises(subprocess.TimeoutExpired):
        ticket.wait(0.05)
    models.close_workers() if how == "close" else getattr(ticket, how)()
    assert ticket.wait(8) != 0 and wait_gone(lab.runs()[0][1])
    assert [resident for _, _, resident in lab.runs()] == [True]                          # 取消不會換個方式再跑一次
    assert ticket.stdout.readline() == ""
    assert finish(lab.ask("ok:之後"))[:2] == (0, ["完成 之後"])


def test_a_model_nobody_uses_leaves_the_memory(lab, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_RESIDENT_IDLE_SECONDS", "0.4")
    assert finish(lab.ask("ok:一"))[0] == 0
    assert wait_gone(lab.runs()[0][1])
    monkeypatch.setenv("TWOBYTEASR_RESIDENT_IDLE_SECONDS", "30")
    assert finish(lab.ask("ok:二"))[0] == 0
    time.sleep(0.6)
    assert psutil.pid_exists(lab.runs()[1][1])


def test_a_task_cancelled_while_waiting_for_its_turn_never_starts(lab):
    class Cancelled(Exception):
        pass

    def stop():
        raise Cancelled
    first = lab.ask("hang:前面")
    assert first.stdout.readline().strip() == "開始"
    with pytest.raises(Cancelled):
        lab.ask("ok:後面", check=stop)
    first.kill()
    assert [name for name, _, _ in lab.runs()] == ["前面"]
    assert finish(lab.ask("ok:再來"))[0] == 0


def test_the_temporary_code_folder_goes_with_the_program(lab, monkeypatch, tmp_path):
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    assert finish(lab.ask("ok:一", script=lab.script("moss_worker.py")))[0] == 0
    assert len(list(tmp_path.glob("moss-resident-modules-*"))) == 1
    models.close_workers()
    assert not list(tmp_path.glob("moss-resident-modules-*"))
