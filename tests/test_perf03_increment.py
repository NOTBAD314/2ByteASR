"""Full-table equivalence and guarded post-paint completion."""
import json
from types import SimpleNamespace as NS

import pytest

from tests import test_caption_handoff_memory as memory
from twobyteasr.subtitle_rules import chinese_script as cs


@pytest.mark.parametrize("name", ["TABLE_PATH", "REVERSE_TABLE_PATH"])
def test_shipped_matches_unindexed(tmp_path, name, monkeypatch):
    path = getattr(cs, name)
    # Change only whitespace to force the unindexed reference implementation.
    reference = tmp_path / "alternate.json"
    reference.write_bytes(path.read_bytes()+b"\n")
    table = cs._load(path)
    other = cs._load(reference)
    assert table == other
    assert list(table[0].items()) == list(other[0].items())
    assert list(table[1].items()) == list(other[1].items())
    assert len(table[1]) > 1000
    for text in ("头发后来台湾，繁體測試 123 ABC 日本語 ☃", " ".join(table[1]), "".join(table[0])):
        result = cs._convert(text, table)
        assert len(result) == len(text) and result == cs._convert(text, other)
    monkeypatch.setattr(cs, "_TABLE", table)
    monkeypatch.setattr(cs, "_FOLD", None)
    original = cs.fold_map()
    monkeypatch.setattr(cs, "_TABLE", other)
    monkeypatch.setattr(cs, "_FOLD", None)
    assert cs.fold_map() == original


def test_no_table_and_user_table(tmp_path):
    path = tmp_path / "test.json"
    assert cs._load(path) == ({}, {}, {})
    path.write_bytes(b"invalid")
    assert cs._load(path) == ({}, {}, {})
    path.write_text(json.dumps(dict(chars={"a":"b","bad":"c"},
        phrases={"aa":"ok","abc":"z"},same=["aa","bb"])), encoding="utf8")
    assert cs._load(path) == ({"a":"b"},{"aa":"ok","bb":None},{"a":2,"b":2})


@pytest.mark.parametrize("mode", [
    "ordinary", "live", "playing", "intended", "seek", "decode", "newer",
    "hidden", "inside-paint", "closed", "published-seek", "generation",
])
def test_ripple_uses_next_turn_only_when_safe(monkeypatch, mode):
    rig = memory.Replay("test_playhead_moved_before_finish")
    rig.setUp()
    page, owner = rig.page, rig.owner
    tasks = []
    monkeypatch.setattr(memory.Timer, "singleShot",
                        staticmethod(lambda delay, *args: tasks.append(args[-1])))
    page.video._paused = mode != "playing"
    page.video.playback_intended = mode == "intended"
    owner.schedule(page.project, 1, ripple=mode != "ordinary")
    for w in owner.widgets:
        w.testAttribute = lambda *_: mode == "inside-paint"
        owner.eventFilter(w, NS(type=lambda:"paint"))
    assert owner.timer.delay == 16 and not rig.events
    if mode in ("seek","decode"):
        page._caption_seek_preparation = NS(pending={"phase":mode})
    if mode == "published-seek":
        rig.seek()
    if mode == "hidden":
        page.timeline.isVisible = lambda:False
    if mode == "newer":
        rig.publish(2)
    if mode == "closed":
        page._close_requested = True
    if mode == "generation":
        page.session.generation += 1
    for callback in tasks:
        callback()
    if mode == "live":
        assert owner.pending is None and rig.labels().count("state") == 1
    else:
        assert not rig.events
    if mode == "newer":
        assert owner.pending[1] == 2 and owner.timer.delay == 64
    owner.finish()
    assert rig.labels().count("state") == int(mode not in ("closed","generation"))
    if mode == "published-seek":
        assert rig.labels().count("resume") == 1
