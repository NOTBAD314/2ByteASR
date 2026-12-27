"""共用的暫存（預覽、波形、背景算好的畫面）：同一個結果只算一次、失敗不會留下壞結果、超過上限先丟最久沒用的、正在用的不丟、檔案不見了就重做。"""
import threading
import time

import pytest

from twobyteasr.storage.runtime_cache import CacheIdentity, CacheTelemetry, RuntimeCacheManager


@pytest.fixture
def cache():
    return RuntimeCacheManager(memory_budget_bytes=100, disk_budget_bytes=100)


def run_together(jobs):
    results, threads = [None] * len(jobs), []

    def run(index, job):
        try:
            results[index] = job()
        except BaseException as error:  # noqa: BLE001 - 要拿回主執行緒檢查
            results[index] = error

    for index, job in enumerate(jobs):
        threads.append(threading.Thread(target=run, args=(index, job)))
        threads[-1].start()
    for thread in threads:
        thread.join(20)
        assert not thread.is_alive()
    return results


@pytest.mark.parametrize("kept", [True, False])
def test_many_who_want_the_same_wait_for_one(cache, kept):
    made, go = [], threading.Event()

    def make():
        made.append(1)
        assert go.wait(20)
        return "結果"

    waiting = lambda: cache.get_or_create("k", make, store_memory=kept)
    timer = threading.Timer(.2, go.set)
    timer.start()
    results = run_together([waiting] * 6)
    assert made == [1] and sorted(results) == [("結果", False)] * 5 + [("結果", True)]
    assert cache.get_or_create("k", make, store_memory=kept) == ("結果", not kept) and len(made) == (1 if kept else 2)
    assert cache.snapshot()["inflight"] == 0


def test_a_failure_reaches_everyone_and_is_not_kept(cache):
    go = threading.Event()

    def broken():
        assert go.wait(20)
        raise OSError("磁碟壞了")

    threading.Timer(.2, go.set).start()
    results = run_together([lambda: cache.get_or_create("k", broken)] * 4)
    assert all(isinstance(error, OSError) for error in results) and cache.get_memory("k") is None
    assert cache.get_or_create("k", lambda: "好了") == ("好了", True)                                      # 之後再要就重做
    with pytest.raises(KeyboardInterrupt):
        cache.get_or_create("other", lambda: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert cache.snapshot()["inflight"] == 0


def test_different_results_do_not_wait_for_each_other(cache):
    slow = threading.Event()
    thread = threading.Thread(target=lambda: cache.get_or_create("slow", lambda: slow.wait(20)))
    thread.start()
    began = time.monotonic()
    assert cache.get_or_create("fast", lambda: 1) == (1, True) and time.monotonic() - began < 5
    slow.set()
    thread.join(20)


def test_the_longest_unused_goes_first_when_it_gets_full(cache):
    for name in "abc":
        cache.put_memory(name, name.upper(), size_bytes=30)
    assert cache.get_memory("a") == "A"                                                                         # 剛用過
    cache.put_memory("d", "D", size_bytes=30)
    assert [cache.get_memory(name) for name in "abcd"] == ["A", None, "C", "D"] and cache.snapshot()["memory_bytes"] == 90
    cache.put_memory("c", "C2", size_bytes=40)                                                                  # 換新的不會重複計算大小
    assert cache.get_memory("c") == "C2" and cache.snapshot()["memory_bytes"] == 100 and cache.snapshot()["memory_entries"] == 3


def test_what_is_in_use_is_kept_until_it_is_given_back(cache):
    cache.put_memory("a", "A", size_bytes=60)
    cache.pin("a")
    cache.pin("a")
    cache.put_memory("b", "B", size_bytes=60)
    assert cache.get_memory("a") == "A" and cache.get_memory("b") is None
    cache.unpin("a")
    cache.put_memory("a", "A2", size_bytes=60)                                                                 # 還有一個人在用
    cache.put_memory("b", "B", size_bytes=60)
    assert cache.get_memory("a") == "A2"
    cache.unpin("a")
    cache.unpin("a")
    cache.put_memory("b", "B", size_bytes=60)
    assert cache.get_memory("a") is None and cache.get_memory("b") == "B"


def test_less_memory_takes_effect_at_the_next_look():
    room = [100]
    cache = RuntimeCacheManager(memory_budget_provider=lambda: room[0])
    for name in "abc":
        cache.put_memory(name, name, size_bytes=30)
    room[0] = 40
    assert cache.get_memory("c") == "c" and cache.get_memory("a") is None and cache.snapshot()["memory_bytes"] == 30


def picture(folder, name, size=40):
    path = folder / name
    path.write_bytes(b"x" * size)
    return path


def test_files_are_kept_in_bounds_too(cache, tmp_path):
    files = {name: picture(tmp_path, name) for name in "abc"}
    cache.register_artifact("a", files["a"])
    cache.register_artifact("b", files["b"])
    assert cache.artifact_path("a") == files["a"].resolve()
    cache.register_artifact("c", files["c"])
    assert files["a"].exists() and not files["b"].exists() and files["c"].exists() and cache.artifact_path("b") is None
    assert cache.snapshot()["artifact_bytes"] == 80
    cache.register_artifact("p", picture(tmp_path, "p", 90), project_pinned=True)
    cache.register_artifact("q", picture(tmp_path, "q", 90))
    assert (tmp_path / "p").exists()                                                                            # 工程還要用的不刪


def test_a_file_that_is_gone_is_not_offered_again(cache, tmp_path):
    path = picture(tmp_path, "a")
    cache.register_artifact("a", path)
    path.unlink()
    assert cache.artifact_path("a") is None and cache.snapshot()["artifact_entries"] == 0
    with pytest.raises(FileNotFoundError):
        cache.register_artifact("a", path)
    assert cache.artifact_path("a") is None


def test_the_numbers_tell_what_really_happened(cache):
    cache.get_memory("a")
    cache.get_or_create("a", lambda: 1, prefetch=True)
    cache.get_memory("a")
    cache.record_cancel("a")
    cache.record_cancel("a", stale=True)
    counts = cache.telemetry.snapshot()["counts"]
    assert {name: counts.get(name, 0) for name in ("memory_hit", "prefetch", "generate", "cancel", "stale_drop")} == dict(memory_hit=1, prefetch=1, generate=1, cancel=1, stale_drop=1)
    assert counts["miss"] == 2 and isinstance(cache.telemetry, CacheTelemetry)


def test_any_difference_in_what_it_was_made_from_is_another_result():
    import dataclasses
    fields = [field.name for field in dataclasses.fields(CacheIdentity)]
    base = {name: "x" for name in fields}
    first = CacheIdentity(**base)
    keys = {first.key} | {CacheIdentity(**{**base, name: "y"}).key for name in fields}
    assert len(keys) == len(fields) + 1 and CacheIdentity(**base).key == first.key
