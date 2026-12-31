"""Regression checks for large readbacks and the GUI-only collector."""
import gc
import json
import os
import sys
import weakref

import pytest

from scripts.probe_stage6_gc import GcTrace
from twobyteasr.playback import playback_gc_budget as policy
from twobyteasr.projects import studio_project as disk
from twobyteasr.projects.project_recovery_inspection import inspect_recovery


@pytest.mark.parametrize("counts,busy,expected", [
    ((416781, 7, 0), False, [1]),
    ((416781, 7, 0), True, []),
    ((416781, 1, 0), False, [0]),
    ((900, 7, 0), False, [0]),
    ((416781, 7, 12), False, [2]),
])
def test_large_promotion_batch_only_combined_when_idle(monkeypatch, counts, busy, expected):
    seen = []
    obj = policy.GuiThreadCollector()
    obj.active = True
    monkeypatch.setattr(policy.gc, "isenabled", lambda: False)
    monkeypatch.setattr(policy.gc, "get_threshold", lambda: (700, 10, 10))
    monkeypatch.setattr(policy.gc, "get_count", lambda: counts)
    monkeypatch.setattr(policy.gc, "collect", seen.append)
    monkeypatch.setattr(policy, "_collect_observed", lambda generation, **_: seen.append(generation))
    monkeypatch.setattr(policy.project_read_cache, "trim", lambda: None)
    monkeypatch.setattr(obj, "_deferring", lambda: busy)
    monkeypatch.setattr(obj, "full_due", lambda: True)
    obj.tick()
    if sys.version_info >= (3, 14) and expected == [1]:
        expected = [0]  # no gen-1 promotion in the two-generation collector
    assert seen == expected


def test_observation_does_not_walk_the_heap_or_retain_a_page(monkeypatch):
    class Page:
        pass

    monkeypatch.setattr(gc, "get_objects", lambda *_: pytest.fail("heap walk in a callback"))
    page = Page()
    page._ass_worker_running = True
    ref = weakref.ref(page)
    callbacks = list(gc.callbacks)
    enabled, thresholds = gc.isenabled(), gc.get_threshold()
    probe = GcTrace(limit=1).start()
    try:
        probe.action("delete", page, background="save")
        del page
        assert ref() is None
        gc.collect(0)
        gc.collect(0)
    finally:
        report = probe.stop()
    assert list(gc.callbacks) == callbacks
    assert (gc.isenabled(), gc.get_threshold()) == (enabled, thresholds)
    assert report["dropped"] >= 1
    row, = report["rows"]
    assert row["context"]["ass_running"] and row["context"]["action"] == "delete"
    assert row["entry"] <= row["start"] <= row["end"] <= row["exit"]
    assert row["thread_ms"] >= 0 and row["process_ms"] >= 0
    json.dumps(report)


def _legacy_checkpoint(tmp_path, changed=True):
    p = disk.SubtitleProject(media=disk.StudioMedia(path=""),
                            cues=[disk.StudioCue("a", 0, 1000, "official")])
    path = disk.save_project(p, tmp_path / "base.2byteproj")
    (tmp_path / "autosave").mkdir()
    if changed:
        p.cues[0].text = "recovered"
    target = disk.save_autosave(p, path)
    target.with_name(target.stem + ".fingerprint.json").unlink()
    os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns-10**9))
    return path, disk.load_project(path), target


@pytest.mark.parametrize("changed", [True, False])
def test_legacy_recovery_reads_once_without_retaining_duplicate(tmp_path, monkeypatch, changed):
    path, official, target = _legacy_checkpoint(tmp_path, changed)
    refs = []
    original = disk.load_project

    def observe(candidate):
        assert candidate == target
        recovered = original(candidate)
        refs.append(weakref.ref(recovered))
        return recovered

    monkeypatch.setattr(disk, "load_project", observe)
    check = inspect_recovery(path, official)
    assert check.matches(path, official) and check.equivalent is not changed
    assert len(refs) == 1
    if changed:
        assert check.recovered is refs[0]() and check.recovered.cues[0].text == "recovered"
    else:
        assert check.recovered is None
    del check
    gc.collect()
    assert refs[0]() is None


def test_changed_checkpoint_does_not_lend_old_graph(tmp_path, monkeypatch):
    path, official, target = _legacy_checkpoint(tmp_path)
    original = disk.load_project
    calls = []

    def swap(candidate):
        calls.append(candidate)
        recovered = original(candidate)
        if len(calls) == 1:
            value = json.loads(target.read_bytes())
            value["cues"][0]["text"] = "a newer recovery"
            target.write_text(json.dumps(value), encoding="utf8")
        return recovered

    monkeypatch.setattr(disk, "load_project", swap)
    check = inspect_recovery(path, official)
    assert calls == [target, target]
    assert check.recovered.cues[0].text == "a newer recovery"
