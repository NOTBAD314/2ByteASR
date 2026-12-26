"""中斷後續跑與分批送出：只重用真的相同的那一段，缺一筆就不收；服務忙時放慢、恢復後加快，順序與內容不變。"""
import gzip
import json
import threading
import time
from concurrent.futures import CancelledError
from types import SimpleNamespace

import numpy as np
import pytest

import subtitle_core  # noqa: F401  載入順序
from twobyteasr.providers.adaptive_chunks import SubtitleFormatIsolation, budgeted_subtitle_batches, dispatch, format_isolation_for
from twobyteasr.recognition.alignment_checkpoints import run_cached
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context

SOUND = np.random.default_rng(5).normal(size=16000 * 12).astype(np.float32)


def part(number, start, end, text="今日は", **more):
    return dict(id=str(number), text=text, language="Japanese", window_start_ms=start, window_end_ms=end, **more)


class Machine:
    """對齊程式：收到什麼就對齊什麼，並記下來。"""

    def __init__(self, change=lambda rows: rows):
        self.asked, self.change = [], change

    def __call__(self, jobs):
        self.asked.append([job["id"] for job in jobs])
        rows = [dict({key: job[key] for key in ("id", "text", "language", "window_start_ms", "window_end_ms")}, status="aligned", words=[[job["text"], job["window_start_ms"], job["window_end_ms"]]]) for job in jobs]
        return dict(model="m", results=self.change(rows))


@pytest.fixture
def place(tmp_path):
    with activate_runtime_context(RuntimeContext(alignment_checkpoint_dir=str(tmp_path))):
        yield tmp_path


def run(jobs, machine, sound=SOUND, engine="e1", **options):
    return run_cached(sound, jobs, identity={"engine": engine}, runner=machine, **options)


@pytest.mark.parametrize("change", [dict(text="明日は"), dict(language="Chinese"), dict(window_start_ms=1100), dict(window_end_ms=2100), dict(speaker="S2"), dict(parent_ids=["p2"]), dict(artificial_padding_samples=[10, 0])], ids=lambda change: next(iter(change)))
def test_anything_that_could_change_the_answer_is_done_again(place, change):
    machine, plain = Machine(), part(1, 1000, 2000)
    run([plain], machine)
    run([{**plain, "id": "9"}], machine)
    assert machine.asked == [["1"]]                                                              # 只是換了編號，直接用存的
    run([{**plain, **change}], machine)
    assert len(machine.asked) == 2
    run([plain], machine, engine="e2")
    assert len(machine.asked) == 3


def test_sound_around_the_part_counts_only_when_it_may_be_heard(place):
    machine = Machine()
    alone, joined = part(1, 5000, 6000), part(2, 5000, 6000, material_contiguous=True)
    run([alone, joined], machine)
    near, far = SOUND.copy(), SOUND.copy()
    near[4500 * 16] += 1                                                                       # 前面半秒
    far[3900 * 16] += 1                                                                        # 前面 1.1 秒
    run([alone, joined], machine, far)
    assert machine.asked == [["1", "2"]]
    run([alone, joined], machine, near)
    assert machine.asked[1:] == [["2"]]
    after = SOUND.copy()
    after[6900 * 16] += 1
    run([alone, joined], machine, after)
    assert machine.asked[2:] == [["2"]]
    inside = SOUND.copy()
    inside[5500 * 16] += 1
    run([alone, joined], machine, inside)
    assert machine.asked[3:] == [["1", "2"]]


def test_the_answer_keeps_the_order_and_the_names_that_were_asked(place):
    machine = Machine()
    jobs = [part(number, number * 1000, number * 1000 + 900, f"第{number}句") for number in range(6)]
    run(jobs[1:4], machine)
    mixed = [{**jobs[number], "id": f"n{number}"} for number in (5, 2, 0, 3, 1, 4)]
    result = run(mixed, machine)
    assert machine.asked == [["1", "2", "3"], ["n5", "n0", "n4"]]
    assert [(row["id"], row["text"], row["words"][0][1]) for row in result["results"]] == [(f"n{number}", f"第{number}句", number * 1000) for number in (5, 2, 0, 3, 1, 4)]
    assert result["checkpoint_hits"] == 3 and result["checkpoint_jobs"] == 6 and set(result["window_hashes"]) == {row["id"] for row in mixed}
    result["results"][0]["words"].clear()
    assert run(mixed, machine)["results"][0]["words"]                                             # 改到回傳值不影響存的那份


@pytest.mark.parametrize("change", [lambda rows: rows[:1], lambda rows: [rows[0], rows[0]], lambda rows: [*rows, dict(rows[0], id="x")], lambda rows: [], lambda rows: [rows[0], dict(rows[1], id="other")]], ids=["one missing", "twice", "one too many", "none", "another name"])
def test_an_incomplete_answer_is_not_accepted(place, change):
    with pytest.raises(ValueError):
        run([part(1, 0, 900), part(2, 1000, 1900)], Machine(change))
    assert not list(place.glob("*.json.gz"))


def test_a_part_that_failed_is_reported_but_never_kept(place):
    failed = Machine(lambda rows: [rows[0], dict(rows[1], status="failed"), dict(rows[2], text="別的字")])
    jobs = [part(1, 0, 900), part(2, 1000, 1900), part(3, 2000, 2900)]
    result = run(jobs, failed)
    assert [row["status"] for row in result["results"]] == ["aligned", "failed", "aligned"] and len(list(place.glob("*.json.gz"))) == 1 and not list(place.glob("*.tmp"))
    again = Machine()
    assert run(jobs, again)["checkpoint_hits"] == 1 and again.asked == [["2", "3"]]


@pytest.mark.parametrize("damage", [lambda saved: saved["row"].update(words=[]), lambda saved: saved["identity"].update(text="別的"), lambda saved: saved.update(checksum="0"), lambda saved: saved.pop("row"), lambda saved: saved["row"].update(status="failed")], ids=["words", "identity", "checksum", "no row", "failed"])
def test_a_changed_file_is_not_trusted(place, damage):
    machine = Machine()
    run([part(1, 0, 900)], machine)
    file, = place.glob("*.json.gz")
    saved = json.loads(gzip.decompress(file.read_bytes()))
    damage(saved)
    file.write_bytes(gzip.compress(json.dumps(saved).encode()))
    assert run([part(1, 0, 900)], machine)["results"][0]["words"] and len(machine.asked) == 2
    file.write_bytes(file.read_bytes()[:-20])
    run([part(1, 0, 900)], machine)
    assert len(machine.asked) == 3
    run([part(1, 0, 900)], machine)
    assert len(machine.asked) == 3                                                                # 修好了，下次可用


def test_a_stopped_or_finished_task_does_nothing_more(place):
    from twobyteasr.recognition.service import CancelledError as Stopped
    machine, calls = Machine(), []

    def stop():
        calls.append(1)
        if len(calls) > 2:
            raise Stopped("停止")
    with pytest.raises(Stopped):
        run([part(number, number * 1000, number * 1000 + 900) for number in range(5)], machine, check=stop)
    assert machine.asked == []

    def other_task(rows):
        entered.__enter__()
        return rows
    entered = activate_runtime_context(RuntimeContext(alignment_checkpoint_dir=str(place)))
    try:
        with pytest.raises(Stopped):
            run([part(1, 0, 900)], Machine(other_task))
    finally:
        entered.__exit__(None, None, None)
    assert not list(place.glob("*.json.gz"))


# ---------------------------------------------------------------- 雲端分段：同時送幾個

class Refused(Exception):
    def __init__(self, retryable=True, retry_after=0.):
        super().__init__("忙")
        self.retryable, self.retry_after = retryable, retry_after


class Cloud:
    def __init__(self, answer=lambda index, attempt: None, wait=.005):
        self.answer, self.wait, self.tries, self.now, self.most, self.lock, self.done, self.limits, self.sent = answer, wait, {}, 0, 0, threading.Lock(), [], [], 0

    def load(self, job, check):
        index, _span = job
        with self.lock:
            self.tries[index] = attempt = self.tries.get(index, 0) + 1
            self.now += 1
            self.most = max(self.most, self.now)
        try:
            pause = self.answer(index, attempt)
            time.sleep(pause if isinstance(pause, float) else self.wait)
            check()
            return (index, None, "failed", pause) if isinstance(pause, Exception) else (index, f"文字{index}", "received", None)
        finally:
            with self.lock:
                self.now -= 1

    def run(self, count, workers, check=lambda: None):
        dispatch(enumerate(range(count)), workers, self.load, self.done.append, check, lambda: setattr(self, "sent", self.sent + 1), lambda cap, why: self.limits.append((cap, why)))
        return self


def test_every_part_is_sent_once_and_the_speed_grows_step_by_step():
    cloud = Cloud().run(60, 6)
    assert sorted(row[0] for row in cloud.done) == list(range(60)) and all(count == 1 for count in cloud.tries.values()) and cloud.sent == 60
    grown = [cap for cap, why in cloud.limits if why == "success"]
    assert grown[0] == 3 and set(grown) == {3, 4, 5, 6} and cloud.most <= 6                       # 一次只加一個，最多到設定的數量
    single = Cloud().run(5, 1)
    assert single.most == 1 and len(single.done) == 5 and single.limits == []


def test_a_busy_service_is_asked_again_later_and_less():
    cloud = Cloud(lambda index, attempt: Refused() if index == 1 and attempt < 3 else None).run(6, 4)
    assert sorted(row[0] for row in cloud.done) == list(range(6)) and all(row[3] is None for row in cloud.done) and cloud.tries[1] == 3 and cloud.sent == 8
    assert (1, "provider_rejected") in cloud.limits
    waited = Cloud(lambda index, attempt: Refused(retry_after=.4) if attempt == 1 and index == 0 else None)
    began = time.monotonic()
    waited.run(1, 2)
    assert time.monotonic() - began >= .4 and waited.tries == {0: 2}


@pytest.mark.parametrize("error, tries", [(Refused(False), 1), (Refused(True, 121.), 1), (Refused(True, float("inf")), 1), (Refused(True), 3)], ids=["final", "too long a wait", "never", "always busy"])
def test_a_part_that_cannot_be_done_stops_new_requests_and_is_handed_over(error, tries):
    cloud = Cloud(lambda index, attempt: error if index == 0 else None, wait=.01).run(30, 2)
    assert cloud.tries[0] == tries and [row for row in cloud.done if row[0] == 0][0][3] is error
    assert len(cloud.tries) < 30 and sorted(row[0] for row in cloud.done) == sorted(cloud.tries)          # 已送出的都有交代，後面的不再花錢


def test_a_slow_service_is_given_less_at_once():
    cloud = Cloud(lambda index, attempt: .5 if index == 12 else .01).run(16, 4)
    assert any(why == "latency" for _cap, why in cloud.limits) and len(cloud.done) == 16


def test_stopping_leaves_nothing_running():
    stop = threading.Event()

    def check():
        if stop.is_set():
            raise CancelledError("停止")
    cloud = Cloud(lambda index, attempt: (stop.set(), .05)[1] if index == 3 else .02)
    with pytest.raises(CancelledError):
        cloud.run(50, 3, check)
    seen = len(cloud.tries)
    time.sleep(.2)
    assert len(cloud.tries) == seen < 50 and cloud.now == 0


# ---------------------------------------------------------------- 字幕分批

def lines(*lengths):
    return [SimpleNamespace(text="字" * length, number=number) for number, length in enumerate(lengths)]


def test_batches_keep_order_and_leave_big_ones_alone():
    rows = lines(*[10] * 9)
    batches = budgeted_subtitle_batches(rows, (4, 10_000))
    assert [row for batch in batches for row in batch] == rows and [len(batch) for batch in batches] == [4, 4, 1]
    assert [len(batch) for batch in budgeted_subtitle_batches(rows, (100, 42 * 3))] == [3, 3, 3]
    alone = budgeted_subtitle_batches(rows, (4, 10_000), isolate=lambda row: row.number in (0, 5))
    assert [[row.number for row in batch] for batch in alone] == [[0], [1, 2, 3, 4], [5], [6, 7, 8]]
    assert [len(batch) for batch in budgeted_subtitle_batches(rows, (1, 1))] == [1] * 9 and budgeted_subtitle_batches([], (1, 1)) == []
    for bad in ((0, 5), (5, 0), (-1, 5)):
        with pytest.raises(ValueError):
            budgeted_subtitle_batches(rows, bad)


def test_splitting_after_a_bad_format_is_limited():
    tree = SubtitleFormatIsolation(100)
    assert not tree.admit("rate_limit", 50) and not tree.admit("parse_failure", 1) and not tree.admit("parse_failure", 50, expired=True) and not tree.admit("parse_failure", 50, aborted=True)
    allowed = 0
    while tree.admit("coverage_mismatch", 50):
        allowed += 1
    assert allowed == 14 and not tree.admit("parse_failure", 50)
    assert SubtitleFormatIsolation(10 ** 6).remaining_pairs == 16 and SubtitleFormatIsolation(1).remaining_pairs == 0 and SubtitleFormatIsolation(0).remaining_pairs == 0 and SubtitleFormatIsolation(33).remaining_pairs == 12
    for category in ("structured_schema_error", "structured_json_parse_error", "structured_output_schema", "structured_output", "structured_empty_response", "parse_failure", "empty_response", "format_mismatch", "coverage_mismatch", "structured_output_truncated", "structured_output_truncated_before_answer"):
        assert SubtitleFormatIsolation(100).admit(category, 2), category
    mine = SubtitleFormatIsolation(50)
    assert format_isolation_for(mine, None, "polish", "zh", "anything", 1, 3) is mine
    assert format_isolation_for(None, None, "polish", "zh", "parse_failure", 31, 0) is None and format_isolation_for(None, None, "polish", "zh", "parse_failure", 50, 1) is None and format_isolation_for(None, None, "polish", "zh", "timeout", 50, 0) is None
