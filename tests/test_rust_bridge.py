"""Set TWOBYTE_TIMELINE_DLL to the Rust release library for cross-ABI tests."""
import gc
import os
import random
import weakref
from concurrent.futures import ThreadPoolExecutor

import pytest

from twobyteasr.timeline.rust_bridge import RustHistory, RustTimeline


@pytest.fixture
def dll():
    path = os.environ.get("TWOBYTE_TIMELINE_DLL")
    if not path:
        pytest.skip("Rust timeline not configured")
    return path


def test_explicit_absolute_opt_in(monkeypatch, tmp_path):
    monkeypatch.delenv("TWOBYTE_TIMELINE_DLL", raising=False)
    assert RustTimeline.from_env() is None
    for path in ("relative.dll", str(tmp_path / "absent.dll")):
        monkeypatch.setenv("TWOBYTE_TIMELINE_DLL", path)
        assert RustTimeline.from_env() is RustHistory.from_env() is None


def test_projection_boundaries_reuse_no_history_or_journal(dll):
    class Project:
        @property
        def journal(self):
            raise AssertionError("unexpected history read")

        def rows(self):
            yield ("视频", "a"), "V1", 0, 10, 0
            yield "b", "V1", 10, 20, 4
            yield "中文", "字幕", 10, 21, 0

    project = Project()
    ref = weakref.ref(project)
    t = RustTimeline(dll)
    assert t.replace(project.rows())
    rev = t.revision
    assert t.replace(project.rows())
    del project
    gc.collect()
    assert ref() is None
    assert t.point(9) == [("视频", "a")]
    assert t.point(10) == ["b", "中文"]
    assert t.query(8, 12, "字幕") == ["中文"]
    assert t.query(10, 10) == t.point(-1) == t.point(10, "V2") == []
    assert t.snap(15, 5, "V1") == 10
    assert t.snap(15, 4) == -1
    assert t.snap(19, 2, exclude_id="b") == 21
    assert t.revision == rev
    assert t.sync([("b", "V2", 25, 35, 4)], removed=["中文"])
    assert t.point(11) == []
    assert t.point(29, "V2") == ["b"]
    assert t.revision == rev + 1
    assert t.replace([])
    assert t.query(0, 100) == []
    t.close()
    t.close()
    assert t.point(0) is None and not t.sync([])


def test_large_output_buffer_and_shared_handle(dll):
    t = RustTimeline(dll)
    assert t.replace((i, i % 5, i, i + 100, 0) for i in range(1000))
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(t.point, range(1000)))
    for tick, result in enumerate(results):
        assert result == list(range(max(0, tick - 99), tick + 1))
    assert t.query(0, 1000) == list(range(1000))


def test_shadow_mismatch_discards_native_and_live_does_not_compute_reference(dll):
    t = RustTimeline(dll)
    assert t.sync([("a", "V1", 1, 10, 0)])
    assert t.point(1, reference=lambda: pytest.fail("double work")) == ["a"]
    t.shadow = True
    assert t.point(1, reference=lambda: ("a",)) == ["a"]
    assert t.snap(1, 1, reference=lambda: 1) == 1
    assert t.point(1, reference=lambda: []) is None
    assert "mismatch" in t.error
    assert t.point(1) is None


@pytest.mark.parametrize("bad", [[("a", "V1", 2, 2, 0)],
                                 [("a", "V1", 1, 1 << 64, 0)],
                                 [("a", "V1", 1, 5, 0)] * 2])
def test_invalid_batch_never_leaves_stale_projection(dll, bad):
    t = RustTimeline(dll)
    assert t.sync([("a", "V1", 0, 1, 0)])
    assert not t.sync(bad)
    assert t.error and t.point(0) is None


def test_mixed_history_against_independent_python_snapshots(dll):
    rng = random.Random(3721)
    keys = tuple(range(24))
    states = [{i: (i, "V1", i, i + 10, 0) for i in keys}]
    h = RustHistory(dll)
    assert h.seed(states[0].values())
    assert not h.seed([]) and not h.undo()

    def check(expected):
        assert [h.get(k) for k in keys] == [expected.get(k) for k in keys]

    for step in range(500):
        current = states[-1].copy()
        changed, removed = [], []
        for k in rng.sample(keys, rng.randrange(1, 5)):
            if k in current and rng.randrange(4) == 0:
                del current[k]
                removed.append(k)
            else:
                start = rng.randrange(100)
                row = (k, rng.choice(("V1", "A1", "字幕")), start, start + 5, step + 1)
                current[k] = row
                changed.append(row)
        assert h.apply(changed, removed)
        states.append(current)
        check(current)
    for state in reversed(states[:-1]):
        assert h.undo()
        check(state)
    assert not h.undo()
    for state in states[1:]:
        assert h.redo()
        check(state)
    assert not h.redo() and h.undo()
    assert h.apply([("branch", "A2", 0, 1, 0)])
    assert not h.redo() and h.undo()
    check(states[-2])
    assert h.get("branch") is None and h.error is None


def test_native_commands_locked_lane_source_time_and_one_undo_per_batch(dll):
    h = RustHistory(dll)
    locked = ("hold", "locked", 0, 999, 0)
    rows = [("v", "V1", 0, 100, 30), ("a", "A1", 0, 100, 10),
            ("v2", "V1", 100, 200, 0), locked]
    assert h.seed(rows)
    assert h.split("v", 80, "right")
    assert h.get("right") == ("right", "V1", 80, 100, 110)
    assert h.ripple(20, 30, ["V1", "A1"], [("v", "mid"), ("a", "sound")])
    assert h.get("mid") == ("mid", "V1", 20, 70, 60)
    assert h.get("sound") == ("sound", "A1", 20, 90, 40)
    assert h.get("v2") == ("v2", "V1", 90, 190, 0)
    assert h.shift(["mid", "sound"], 5)
    assert h.get("mid")[2] == h.get("sound")[2] == 25
    assert h.trim("mid", 35, True, ["V1"])
    assert h.get("mid") == ("mid", "V1", 25, 65, 70)
    assert h.trim("mid", 55, False, ["V1"])
    assert h.get("mid") == ("mid", "V1", 25, 55, 70)
    assert h.get("hold") == locked
    assert h.stats()[:2] == (5, 0)
    assert all(h.undo() for _ in range(5))
    assert h.stats()[:2] == (0, 5)
    assert [h.get(r[0]) for r in rows] == rows
    assert all(h.redo() for _ in range(5))
    assert h.get("mid") == ("mid", "V1", 25, 55, 70)
    assert h.get("hold") == locked
