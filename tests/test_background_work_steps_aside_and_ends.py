"""背景工作：取消後程序真的結束、不會卡住也不會多等；播放或拖曳時讓路、結束後立刻接著做；同一張顯示卡一次只給一個模型用，用完會放開；卡死的匯出才停，慢但有動靜的不停。"""
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from twobyteasr.exports import stuck_watch
from twobyteasr.recognition.model_lease import ModelLease
from twobyteasr.system.processes import popen_hidden_subprocess, run_hidden_subprocess, stop_process_tree
from twobyteasr.system.resource_governor import ResourceGovernor, ResourceKind

STUBBORN = "import signal,time;[signal.signal(s,signal.SIG_IGN) for s in (signal.SIGTERM,signal.SIGINT)];print('ready',flush=True);time.sleep(120)"


def started(code=STUBBORN, **options):
    process = popen_hidden_subprocess([sys.executable, "-u", "-c", code], purpose="test", stdout=subprocess.PIPE, **options)
    assert process.stdout.readline().strip() == b"ready"
    return process


def gone(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return True
    return False


# --- 停下來 -----------------------------------------------------------------

def test_a_child_that_ignores_requests_is_really_ended():
    process = started()
    began = time.monotonic()
    assert stop_process_tree(process) is not False and process.poll() is not None and time.monotonic() - began < 3
    assert os.name == "nt" or gone(process.pid)
    code = process.poll()
    stop_process_tree(process)                                                                                  # 再按一次取消也沒事
    assert process.poll() == code


@pytest.mark.parametrize("answers, result, kills", [([None], True, 1), ([subprocess.TimeoutExpired("x", 1), None], True, 2), ([subprocess.TimeoutExpired("x", 1)] * 2, False, 2)])
@pytest.mark.skipif(os.name == "nt", reason="Windows 走 taskkill")
def test_a_stop_with_a_deadline_never_waits_past_it(answers, result, kills):
    waits, calls = list(answers), []

    class Process:
        pid = 1

        def poll(self):
            return None

        def kill(self):
            calls.append("kill")

        def wait(self, timeout):
            calls.append(timeout)
            answer = waits.pop(0)
            if answer:
                raise answer
    assert stop_process_tree(Process(), deadline_monotonic=time.monotonic() + 1.5) is result
    assert calls.count("kill") == kills and all(0 <= limit <= 1.5 for limit in calls if limit != "kill")
    waits[:], calls[:] = [subprocess.TimeoutExpired("x", 1)] * 2, []
    assert stop_process_tree(Process(), deadline_monotonic=time.monotonic() - 5) is False and [limit for limit in calls if limit != "kill"] == [0, 0]
    waits[:] = [subprocess.TimeoutExpired("x", 1)] * 2
    with pytest.raises(subprocess.TimeoutExpired):                                                               # 沒給期限又停不下來：要讓人知道
        stop_process_tree(Process())


def test_a_step_that_takes_too_long_is_ended_and_said_so():
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired) as caught:
        run_hidden_subprocess([sys.executable, "-u", "-c", "import os,time;print(os.getpid(),flush=True);time.sleep(120)"], purpose="test", capture_output=True, timeout=1.5)
    assert time.monotonic() - began < 15
    assert os.name == "nt" or gone(int(caught.value.stdout))                                                    # 已經印出來的還在，程序不在


# --- 讓路 -------------------------------------------------------------------

BACKGROUND = [ResourceKind.PROXY, ResourceKind.WAVEFORM, ResourceKind.ADVANCED_PREVIEW]


@pytest.mark.parametrize("busy", ["set_playback", "set_dragging"])
@pytest.mark.parametrize("kind", BACKGROUND)
def test_background_work_waits_while_the_user_plays_or_drags(busy, kind):
    governor = ResourceGovernor()
    assert not governor.should_yield(kind) and governor.wait_until_allowed(kind, timeout=0)
    getattr(governor, busy)(True)
    assert governor.should_yield(kind) and not governor.should_yield(kind, foreground=True)                     # 使用者自己按的不用等
    began = time.monotonic()
    assert governor.wait_until_allowed(kind, timeout=.2) is False and .15 < time.monotonic() - began < 5
    assert governor.wait_until_allowed(kind, cancelled=lambda: True) is False
    assert governor.snapshot().yield_counts == {kind.value: 2}
    result = []
    thread = threading.Thread(target=lambda: result.append(governor.wait_until_allowed(kind)))
    thread.start()
    time.sleep(.1)
    assert not result
    getattr(governor, busy)(False)
    thread.join(5)
    assert result == [True] and governor.snapshot().yield_counts == {kind.value: 3}


def test_only_so_many_heavy_jobs_at_once_and_each_gives_its_place_back():
    governor = ResourceGovernor()
    limit, running, most, lock = governor.background_limit, [0], [0], threading.Lock()

    def work():
        with governor.lease(ResourceKind.PROXY) as allowed:
            assert allowed
            with lock:
                running[0] += 1
                most[0] = max(most[0], running[0])
            time.sleep(.03)
            with lock:
                running[0] -= 1
    threads = [threading.Thread(target=work) for _ in range(limit * 3 + 2)]
    [thread.start() for thread in threads]
    [thread.join(20) for thread in threads]
    assert most[0] <= limit and governor.snapshot().active == {}
    with pytest.raises(RuntimeError):
        with governor.lease(ResourceKind.WAVEFORM):
            assert governor.snapshot().active == {ResourceKind.WAVEFORM.value: 1}
            raise RuntimeError("做到一半壞了")
    assert governor.snapshot().active == {}


def test_a_waiting_job_can_be_cancelled_and_the_users_own_goes_first():
    governor = ResourceGovernor()
    holders = [governor.lease(ResourceKind.PROXY) for _ in range(governor.background_limit)]
    [holder.__enter__() for holder in holders]
    stop = threading.Event()
    threading.Timer(.2, stop.set).start()
    with governor.lease(ResourceKind.WAVEFORM, cancelled=stop.is_set) as allowed:
        assert allowed is False
    with governor.lease(ResourceKind.WAVEFORM, foreground=True) as allowed:
        assert allowed is True and governor.snapshot().foreground_active == {ResourceKind.WAVEFORM.value: 1}
    with governor.lease(ResourceKind.AI) as allowed:                                                             # 網路上的 AI 不占重工作的位子
        assert allowed is True
    [holder.__exit__(None, None, None) for holder in holders]
    assert governor.snapshot().active == {} and governor.snapshot().foreground_active == {}


# --- 顯示卡 -----------------------------------------------------------------

@pytest.fixture
def card(tmp_path, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_TEST_ROOT", str(tmp_path))
    monkeypatch.setenv("TWOBYTEASR_RESIDENT_IDLE_SECONDS", "60")
    made = []

    def lease():
        made.append(ModelLease())
        return made[-1]
    yield lease
    [item.close() for item in made]


def loaded(lease, key, retired, check=lambda: None):
    lease.enter(key, True, check)
    lease.retire = lambda: retired.append(key)


def test_another_model_takes_the_card_only_after_the_first_is_gone(card):
    lane, retired = card(), []
    loaded(lane, "甲", retired)
    lane.leave()
    lane.enter("甲", True, lambda: None)                                                                        # 同一個模型接著用，不必重載
    lane.leave()
    assert retired == []
    lane.enter("乙", True, lambda: None)
    assert retired == ["甲"] and lane.key == "乙" and lane.retire is None
    lane.leave()


def test_another_program_that_wants_the_card_gets_it_when_the_first_is_idle(card):
    first, second, retired = card(), card(), []
    loaded(first, "甲", retired)
    got = []
    thread = threading.Thread(target=lambda: (second.enter("乙", True, lambda: None), got.append(time.monotonic()), second.leave()))
    thread.start()
    time.sleep(.5)
    assert not got and retired == []                                                                             # 還在用，不能搶
    first.leave()
    thread.join(10)
    assert got and retired == ["甲"] and first.key is None


def test_waiting_for_the_card_can_be_cancelled(card):
    first, second = card(), card()
    first.enter("甲", True, lambda: None)
    until = time.monotonic() + .3

    def check():
        if time.monotonic() > until:
            raise InterruptedError("取消")
    with pytest.raises(InterruptedError):
        second.enter("乙", True, check)
    with pytest.raises(InterruptedError):
        first.enter("丙", True, check)                                                                           # 同一條隊伍裡等的人也能取消
    first.leave()
    second.enter("乙", False, lambda: None)                                                                      # 取消後沒有留下鎖
    second.leave()


def test_an_unused_or_dead_model_leaves_the_card(card, monkeypatch):
    lane, retired = card(), []
    loaded(lane, "甲", retired)
    lane.alive = lambda: False
    lane.leave()
    end = time.monotonic() + 5
    while lane.key is not None and time.monotonic() < end:
        time.sleep(.02)
    assert lane.key is None and retired == ["甲"]
    monkeypatch.setenv("TWOBYTEASR_RESIDENT_IDLE_SECONDS", "0.6")
    loaded(lane, "乙", retired)
    lane.leave()
    time.sleep(.25)
    assert lane.key == "乙"                                                                                       # 剛用完還留著
    end = time.monotonic() + 5
    while lane.key is not None and time.monotonic() < end:
        time.sleep(.02)
    assert retired == ["甲", "乙"]


# --- 卡死的匯出 -------------------------------------------------------------

class Child:
    def __init__(self):
        self.cpu, self.data = 0., 0

    def cpu_times(self):
        return SimpleNamespace(user=self.cpu, system=0.)

    def io_counters(self):
        return SimpleNamespace(read_bytes=self.data, write_bytes=0)


def watching(monkeypatch, *, fed=False, each=lambda child, watch, second: None, seconds=2000):
    """每 2 秒看一次；回傳第幾秒決定停下（None：一直沒停）。"""
    now, child = [1000.], Child()
    monkeypatch.setattr(stuck_watch.time, "monotonic", lambda: now[0])
    import psutil
    monkeypatch.setattr(psutil, "Process", lambda _pid: child)
    watch = stuck_watch.StuckWatch(1, fed=fed)
    for second in range(1, seconds):
        now[0] += 1
        each(child, watch, second)
        if watch.stuck():
            return second
    return None


def test_only_an_export_without_any_sign_of_life_is_stopped(monkeypatch):
    assert watching(monkeypatch) == 180 and watching(monkeypatch, fed=True) == 900
    frames = lambda child, watch, second: watch.line(f"frame={second // 100}")
    assert watching(monkeypatch, each=frames) is None                                                            # 一百秒才一格也算有動
    assert watching(monkeypatch, each=lambda child, watch, second: watch.line("frame=1")) in (180, 182)          # 一直印同一格不算
    assert watching(monkeypatch, each=lambda child, watch, second: watch.line("out_time=N/A")) == 180
    reading = lambda child, watch, second: setattr(child, "data", child.data + 40 * 1024)
    assert watching(monkeypatch, each=reading) is None
    assert watching(monkeypatch, each=lambda child, watch, second: setattr(child, "data", child.data + 300)) == 180
    assert watching(monkeypatch, each=lambda child, watch, second: setattr(child, "cpu", child.cpu + .5)) == 1200     # 只在算、一格都沒出來：等比較久
    assert watching(monkeypatch, each=lambda child, watch, second: setattr(child, "cpu", child.cpu + .01)) == 180


def test_a_computer_that_slept_does_not_count_as_stuck(monkeypatch):
    now, child = [0.], Child()
    monkeypatch.setattr(stuck_watch.time, "monotonic", lambda: now[0])
    import psutil
    monkeypatch.setattr(psutil, "Process", lambda _pid: child)
    watch = stuck_watch.StuckWatch(1)
    now[0] += 9 * 3600
    assert not watch.stuck() and watch.idle == 4
    monkeypatch.setattr(child, "cpu_times", lambda: (_ for _ in ()).throw(psutil.NoSuchProcess(1)))
    now[0] += 9 * 3600
    assert not watch.stuck()                                                                                     # 已經結束的不算卡死
    monkeypatch.setattr(psutil, "Process", lambda _pid: (_ for _ in ()).throw(psutil.NoSuchProcess(1)))
    watch = stuck_watch.StuckWatch(1)
    now[0] += 5000
    assert not watch.stuck()


@pytest.mark.parametrize("encoder, hardware", [("h264_nvenc", True), ("libx264", False), (None, False)])
def test_the_message_says_how_long_and_what_to_do(encoder, hardware):
    command = ["ffmpeg", *(["-c:v", encoder] if encoder else []), "out.mp4"]
    failure = stuck_watch.stuck_failure(command, SimpleNamespace(idle=185., busy=420.), "").evidence
    assert "約 7 分钟" in failure["reason"].replace("约", "約") and failure["retry_cpu"] is hardware and failure["encoder"] == encoder and (failure["idle_seconds"], failure["busy_seconds"]) == (185, 420)
