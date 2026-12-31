"""Selected clips only. Story dependencies must survive the full undoable edit."""
from copy import deepcopy
import json
import os
from pathlib import Path

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.story_fixture import source, observations, BUDGET, ORDER, intervals
from twobyteasr.projects.studio_project import save_project, load_project
from twobyteasr.studio import highlight_story as story
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def ids(plan):
    return [beat.candidate.id for beat in plan.beats]


def rows(p):
    return {item.id: item for item in sequence_of(p).clip_candidates}


def test_same_source_three_edits_with_one_undo_and_restore(app, tmp_path):
    p = source(tmp_path/"silent.mkv")
    original = deepcopy(sequence_of(p).clip_candidates)
    labels = [cue.text for cue in p.cues]
    result = {}
    for mode in ("time", "event", "target"):
        plan = story.arrange(p, mode=mode, target_ms=BUDGET)
        assert not plan.problems
        assert sequence_of(p).is_identity() and sequence_of(p).clip_candidates == original
        chosen = ids(plan)
        assert chosen[0] == "map" and "gx" not in chosen and "g5" in chosen
        assert all(beat.reason and beat.context for beat in plan.beats)
        assert "重复" in plan.omitted["gx"]
        assert all(b.candidate.clip_range == intervals()[b.candidate.id] for b in plan.beats)
        if mode == "time":
            assert chosen == [k for k in intervals() if k != "gx"]
        if mode == "event":
            assert chosen == ["map"]+[event+str(i) for event in "gb" for i in range(6)]
        if mode == "target":
            assert chosen == ["map"]+["g"+str(i) for i in range(6)]
            assert plan.duration_ms == BUDGET
        got = observations(chosen)
        assert got["extra_replays"] == 0
        assert not got["missing_setup_at_first_payoff"] and not got["reversed_beats"]
        result[mode] = dict(got, duration_ms=plan.duration_ms, omitted=plan.omitted,
                            beats=[dict(id=b.candidate.id, event=b.event, roles=b.roles, reason=b.reason,
                                        context=b.context, pinned=b.pinned) for b in plan.beats])
        stack = QUndoStack()
        stack.push(generate_edit_command(p, candidates=plan.candidates()))
        assert stack.count() == 1
        actual = sequence_of(p).segments
        assert [(s.source_in_ms, s.source_out_ms) for s in actual] == [intervals()[k] for k in chosen]
        path = save_project(p, tmp_path/(mode+".2byteproj"))
        restored = load_project(path)
        assert sequence_of(restored).timeline_duration_ms == plan.duration_ms
        assert [(s.source_in_ms, s.source_out_ms) for s in sequence_of(restored).segments] == [
            intervals()[k] for k in chosen]
        recovery = QUndoStack()
        recovery.push(restore_full_sequence_command(restored))
        assert recovery.count() == 1 and sequence_of(restored).is_identity()
        assert [c.text for c in restored.cues] == labels
        stack.undo()
        assert sequence_of(p).is_identity() and not stack.canUndo()
        assert [c.text for c in p.cues] == labels
        assert [c.id for c in sequence_of(p).clip_candidates] == ORDER
    if os.environ.get("QA_CASE"):
        proof = Path(os.environ["TWOBYTE_UNIFIED_HOME"])/"proof"
        proof.mkdir(exist_ok=True)
        (proof/"after.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf8")


def test_roles_refer_to_local_evidence_no_invented_dialogue(tmp_path):
    p = source(tmp_path/"example.mkv")
    # Candidate names and summaries alone are not dialogue.
    for item in rows(p).values():
        item.event_summary = "假的！我已经飞去月球"
        item.clip_reason = "传闻"
        item.context_required = "假消息"
        item.evidence.extend([dict(kind="subtitle", ref="absent", text="我在月球上笑",
                                   start_ms=0, end_ms=400)])
    plan = story.arrange(p, mode="event")
    by_id = {b.candidate.id: b for b in plan.beats}
    for i, role in enumerate(("前因", "目标", "尝试", "转折", "结果", "反应")):
        beat = by_id["g"+str(i)]
        assert role in beat.roles
        assert "月球" not in beat.reason+beat.context
        assert beat.event == by_id["g0"].event != by_id["b0"].event
    assert "g0" in by_id["g4"].requires
    assert "g4" in by_id["g5"].requires
    assert all(not i.danmaku_signal for i in rows(p).values())
    p.cues = []
    for item in rows(p).values():
        item.evidence = []
    weak = story.arrange(p, mode="time")
    assert all("待核" in b.reason for b in weak.beats)
    assert all(not b.requires for b in weak.beats)


def test_pins_budget_and_causality_are_hard_constraints(tmp_path):
    p = source(tmp_path/"example.mkv")
    raw = story.arrange(p, mode="bin")
    assert raw.problems
    assert ids(raw) == [k for k in ORDER if k != "gx"]
    with pytest.raises(ValueError):
        raw.candidates()
    # Protect a second occurrence if the author kept it. Neither duplicate may be discarded here.
    both = story.arrange(p, mode="time", pins={"g5", "gx"})
    assert {"g5", "gx"}.issubset(ids(both))
    assert [b.candidate.id for b in both.beats if b.pinned] == ["map", "g5", "gx"]
    tiny = story.arrange(p, mode="target", target_ms=1000)
    assert "map" in ids(tiny) and tiny.problems
    with pytest.raises(ValueError):
        tiny.candidates()
    conflict = story.arrange(p, mode="event", pins={"g4", "g0"})
    assert ids(conflict).index("g4") < ids(conflict).index("g0")
    assert conflict.problems
    with pytest.raises(ValueError):
        story.arrange(p, mode="event", excluded={"map"})
    gap = story.arrange(p, mode="time", excluded={"g0"})
    assert gap.problems and "g0" not in ids(gap)
    assert sequence_of(p).is_identity()
    assert [c.id for c in sequence_of(p).clip_candidates] == ORDER


def test_only_accepted_same_recording_valid_ranges(tmp_path):
    p = source(tmp_path/"example.mkv")
    c = rows(p)
    c["b0"].status = "ignored"
    c["g1"].status = "suggested"
    chosen = ids(story.arrange(p, mode="time"))
    assert "b0" not in chosen and "g1" not in chosen
    c["g0"].source_path = str(tmp_path/"other.mkv")
    with pytest.raises(ValueError):
        story.arrange(p, mode="target", target_ms=BUDGET)
    c["g0"].source_path = p.media.path
    c["g0"].range_status = "unconfirmed"
    with pytest.raises(ValueError):
        story.arrange(p, mode="time")
    for item in c.values():
        item.status = "suggested"
    with pytest.raises(ValueError):
        story.arrange(p, mode="time")


def test_no_generic_laugh_or_opposite_result_collapse(tmp_path):
    project = source(tmp_path/"test.mkv", long=False)
    c = rows(project)
    for key, line in (("g5", "哈哈哈"), ("b5", "哈哈哈"), ("gx", "原来蓝门没有打开，钥匙不对！")):
        cue = next(r for r in project.cues if r.id=="line-"+key)
        cue.text = line
        c[key].evidence[0]["text"] = line
    plan = story.arrange(project, mode="time")
    assert {"g5","b5","gx","g4"}.issubset(ids(plan))
    assert len(plan.beats) == len(c)


def test_manual_reorder_preview_is_a_copy_and_stales_with_evidence(tmp_path):
    p = source(tmp_path/"example.mkv")
    initial = story.fingerprint(p)
    order = [k for k in intervals()]
    plan = story.arrange(p, mode="bin", order=order)
    assert ids(plan) == [k for k in order if k != "gx"]
    assert not plan.problems
    copies = plan.candidates()
    copies[0].title = "changed"
    assert rows(p)["map"].title != "changed" and story.fingerprint(p)==initial
    rows(p)["g0"].evidence[0]["text"] += "更新"
    assert story.fingerprint(p) != initial
    with pytest.raises(ValueError):
        story.arrange(p, mode="bin", order=order+["g4"])
    with pytest.raises(ValueError):
        story.arrange(p, mode="bin", order=order[:-1])
    with pytest.raises(ValueError):
        story.arrange(p, mode="time", pins={"other"})


def test_nonverbal_context_is_linked_only_with_source_evidence(tmp_path):
    p=source(tmp_path/"silent.mkv",long=False)
    c=rows(p)
    p.cues=[r for r in p.cues if r.id!="line-g0"]
    c["g0"].evidence.clear()
    c["g1"].context_in_ms=c["g0"].source_in_ms
    plan=story.arrange(p,mode="event")
    beats={b.candidate.id:b for b in plan.beats}
    assert "待核" in beats["g0"].reason and not beats["g0"].roles
    assert "g0" in beats["g1"].requires
    gap=story.arrange(p,mode="event",excluded={"g0"})
    assert gap.problems
    assert sequence_of(p).is_identity()


def test_timeline_chapters_are_measured_from_actual_segment_times(app,tmp_path):
    from twobyteasr.timeline.studio_edit_sequence import store_sequence
    p=source(tmp_path/"timeline.mkv",long=False)
    plan=story.arrange(p,mode="event")
    stack=QUndoStack()
    stack.push(generate_edit_command(p,candidates=plan.candidates()))
    expected=story.timeline_chapters(p)
    assert [r["start_ms"] for r in expected]==[0,2000,14000]
    seq=deepcopy(sequence_of(p))
    seq.segments=seq.segments[7:]+seq.segments[1:7]
    seq.segments[0].timeline_out_ms=seq.segments[0].timeline_in_ms+1000
    seq.normalize_timeline()
    store_sequence(p,seq)
    updated=story.timeline_chapters(p)
    assert [r["start_ms"] for r in updated]==[0,11000]
    assert updated[0]["title"]==expected[2]["title"]
    assert updated[1]["title"]==expected[1]["title"]


def test_same_offline_exchange_is_used_across_separate_cuts(tmp_path):
    project=source(tmp_path/"dialogue.mkv",long=False)
    selected=rows(project)
    for key,item in selected.items():
        if key not in ("g0","g1"):
            item.status="ignored"
    project.cues[1].text="现在我在保护队友"
    project.cues[2].text="现在队友在保护我"
    plan=story.arrange(project,mode="time")
    first,second=plan.beats
    assert first.event==second.event
    assert "g0" in second.requires
    assert "反差" in second.reason and "转折" in second.roles
