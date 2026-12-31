"""GUI-thread collector while playback or input defers collection (2026-12-07).

Busy periods used to skip every collection, so a long play left one large
young-generation scan for the first idle tick. A small young generation is
now collected (about 1 ms for 20,000 survivors); generations 1 and 2 still
wait. A drag held still under the pointer counts as input, so a full-heap
collection no longer lands in the middle of it.
"""
from twobyteasr.playback import playback_gc_budget as policy
from twobyteasr.projects import project_read_cache
from twobyteasr.system import memory_budget

GIB = 1024 ** 3


def collector(monkeypatch, *, counts, memory=100, pointer=False, clock=None, available=4 * GIB):
    state = {"counts": counts, "pointer": pointer, "now": 0.0 if clock is None else clock}
    collected = []
    instance = policy.GuiThreadCollector(memory_reader=lambda: memory, clock=lambda: state["now"],
                                         pointer_down=lambda: state["pointer"])
    instance.active = True
    instance._baseline = 0
    instance._last_full = 0.0
    monkeypatch.setattr(policy.gc, "isenabled", lambda: False)
    monkeypatch.setattr(policy.gc, "get_count", lambda: state["counts"])
    monkeypatch.setattr(policy.gc, "get_threshold", lambda: (700, 10, 10))
    monkeypatch.setattr(policy.gc, "collect", lambda generation=2: collected.append(generation) or 0)
    monkeypatch.setattr(memory_budget, "memory_status", lambda: {"available": available})
    monkeypatch.setattr(project_read_cache, "trim", lambda: None)
    monkeypatch.setattr(policy, "_holders", set())
    monkeypatch.setattr(policy, "_interaction_windows", {})
    monkeypatch.setattr(policy, "_collect_observed", lambda generation, **_: collected.append(generation))
    return instance, state, collected


def test_playback_hold_collects_only_a_small_young_generation(monkeypatch):
    instance, state, collected = collector(monkeypatch, counts=(5_000, 50, 50), memory=10 * GIB)
    policy._holders.add("playback")
    instance.tick()
    assert collected == [0]  # gen 2 is due by counts and growth, gen 1 by counts: both wait
    state["counts"] = (instance.YOUNG_BUSY_LIMIT + 1, 50, 50)
    instance.tick()
    assert collected == [0]  # a loading-sized young generation waits for idle too
    state["counts"] = (600, 50, 50)
    instance.tick()
    assert collected == [0]  # under Python's own threshold: nothing to do
    policy._holders.clear()
    state["counts"] = (5_000, 50, 50)
    instance.tick()
    assert collected == [0, 2]  # idle again: the deferred full collection runs


def test_low_memory_still_ends_the_deferral(monkeypatch):
    instance, state, collected = collector(monkeypatch, counts=(5_000, 50, 50), memory=10 * GIB,
                                           available=GIB // 2)
    policy._holders.add("playback")
    instance.tick()
    assert collected == [2]


def test_a_drag_held_still_keeps_full_collections_away(monkeypatch):
    instance, state, collected = collector(monkeypatch, counts=(5_000, 50, 50), memory=10 * GIB, pointer=True)
    instance.note_interaction()
    state["now"] = 5.0  # long past the 1 s input window, the button is still down
    instance.tick()
    assert collected == [0]
    state["pointer"] = False
    state["now"] = 5.5  # released: the window it kept open closes after INPUT_IDLE_S
    instance.tick()
    assert collected == [0, 0]
    state["now"] = 6.1
    instance.tick()
    assert collected == [0, 0, 2]


def test_a_held_pointer_cannot_defer_past_the_growth_guard(monkeypatch):
    memory = [GIB]
    instance, state, collected = collector(monkeypatch, counts=(5_000, 50, 50), pointer=True)
    instance._memory_reader = lambda: memory[0]
    instance.tick()
    assert collected == [0]
    memory[0] += instance.INPUT_MAX_GROWTH
    state["now"] = 30.0
    instance.tick()
    assert collected == [0, 2]


def test_no_input_window_reads_no_clock(monkeypatch):
    instance, state, collected = collector(monkeypatch, counts=(100, 0, 0))
    reads = []
    instance._clock = lambda: reads.append(1) or 0.0
    instance.tick()
    assert reads == [] and collected == []


def test_queued_edits_protect_large_generations_but_cannot_renew_forever(monkeypatch):
    obj, state, actual = collector(monkeypatch, counts=(65000, 30, 0))
    for step in range(11):
        state["now"] = step / 2
        obj.note_caption_publication()
        obj.tick()
        if step < 9:
            assert actual == []
    assert actual == [1, 1]
    state["now"] += 2
    obj.note_caption_publication()
    obj.tick()
    assert actual == [1, 1]
    obj._memory_reader = lambda: 140 * 1024**2
    obj.tick()
    assert actual == [1, 1, 1]


def test_commits_allow_small_collections_and_low_memory(monkeypatch):
    obj, state, actual = collector(monkeypatch, counts=(5000, 30, 0))
    obj.note_caption_publication()
    obj.tick()
    assert actual == [0]
    monkeypatch.setattr(memory_budget, "memory_status", lambda: {"available": GIB})
    obj.tick()
    assert actual == [0, 1]
