"""Rust-first interval proposals and sparse projection against the original commands."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from scripts.verify_document_matched import fixture
from tests.test_unified_native_lifecycle import shell
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject, load_project, save_project_revision
from twobyteasr.projects.unified_document import bind, release, verify_export
from twobyteasr.studio import field_batches, field_projection, managed_projection, timing_proposal
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio.native_intent import FieldCursor
from twobyteasr.timeline.caption_revision import current
from twobyteasr.timeline.managed_caption_splice import prepare_intervals
from twobyteasr.timeline.studio_commands import BatchTimingCommand, EditCueIntervalsCommand
from twobyteasr.timeline.timeline_cue_gesture import CueInterval


@pytest.fixture(autouse=True)
def unified_mode(monkeypatch):
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")


def payload():
    raw = fixture("missing.mp4", 50, 3)
    raw["speakers"].append(dict(id="S01", name="Second"))
    # Older receipts can lack all derived timing fields.
    receipts = {"c0": dict(text="Line 0", evidence_clock_offset_ms=30,
                           words=[dict(start_ms=60010, end_ms=60180, text="Line")]),
                "c1": dict(text="Line 1", word_alignment="aligned", words=[]),
                "c2": dict(text="Line 2")}
    raw["studio_state"].update(
        caption_timeline=dict(version=1, instances=receipts),
        term_word_overrides={"c0": dict(text="Line 0", words=[dict(start_ms=60050, end_ms=60100)])})
    return raw


def make_command(p, mode):
    if mode == "track":
        return EditCueIntervalsCommand(p, {"c0": CueInterval(60100, 60500, "S01")})
    if mode == "trim":
        return BatchTimingCommand(p, {"c0": (60050, 60400)})
    if mode == "batch":
        return BatchTimingCommand(p, {"c0": (60020, 60420), "c1": (60830, 61230),
                                     "c3": (62450, 62850)})
    if mode == "cross":
        return BatchTimingCommand(p, {"c0": (61300, 61500)})
    if mode == "speaker":
        return EditCueIntervalsCommand(p, {"c0": CueInterval(60000, 60400, "S01")})
    if mode == "no_words":
        return BatchTimingCommand(p, {"c2": (61650, 62050)})
    return prepare_intervals(p, {"c0": (60100, 60500, "S01")}, "调整字幕时间与轨道")


def managed(p):
    own_loaded_project(p)
    bind_studio_reader(p)
    assert current(p) is not None


@pytest.mark.parametrize("mode", ["track", "trim", "batch", "managed", "cross", "speaker", "no_words"])
def test_round_trip(shell, tmp_path, monkeypatch, mode):
    page, _ = shell
    release(page.project)
    reference = SubtitleProject.from_dict(payload())
    make_command(reference, "track" if mode == "managed" else mode).redo()
    p = page.project = SubtitleProject.from_dict(payload())
    managed(p)
    stack = page.undo_stack = HistoryStack(page)
    core = bind(p)
    cmd = make_command(p, mode)
    assert cmd is not None
    before = core.client.request("studio_snapshot")
    original = current(p)
    snapshots = []

    replay=managed_projection.project_managed
    def project(project, patches, dirty=None, *, captions=False):
        assert replay(project, patches, dirty, captions=captions)
        snapshots.append(current(project))
        return True

    monkeypatch.setattr(managed_projection, "project_managed", project)
    monkeypatch.setattr(cmd, "redo", lambda: pytest.fail("provisional Python redo"))
    monkeypatch.setattr(cmd, "undo", lambda: pytest.fail("provisional Python undo"))
    stack.push(cmd)
    assert isinstance(stack.command(0), FieldCursor)
    after = core.client.request("studio_snapshot")
    assert snapshots == [current(p)] and current(p) is not original
    assert not vars(p)["_formal_owner"].legacy
    assert after["cues"] == [vars(cue) for cue in reference.cues]
    for field in ("caption_timeline", "term_word_overrides"):
        expected = json.loads(json.dumps(reference.studio_state[field]))
        assert after["studio_state"][field] == expected
        assert current(p).field("studio_state")[field] == expected
    assert original.row_state("c0")[0] == before["studio_state"]["caption_timeline"]["instances"]["c0"]
    verify_export(p)
    stack.undo()
    assert core.client.request("studio_snapshot") == before
    assert current(p).row_state("c0") == original.row_state("c0")
    verify_export(p)
    stack.redo()
    assert core.client.request("studio_snapshot") == after
    assert len(snapshots) == 3
    verify_export(p)
    from twobyteasr.projects.studio_save import capture_manual_save
    path, _ = save_project_revision(capture_manual_save(page, p, 3), tmp_path/"timing.2byteproj", compact=True)
    copy = load_project(path, apply_annotations=False)
    bind_studio_reader(copy)
    try:
        other = bind(copy)
        assert other.head == core.head
        verify_export(copy)
        other.checkout("root")
        restored = other.client.request("studio_snapshot")
        assert restored["cues"] == before["cues"]
        for field in ("caption_timeline", "term_word_overrides"):
            assert restored["studio_state"][field] == before["studio_state"][field]
    finally:
        release(copy)


@pytest.mark.parametrize("locks", [{"locked_cue_ids": ["c0"]}, {"locked_speakers": ["S00"]},
                                   {"locked_speakers": ["S01"]}])
def test_locks_are_checked_again_at_proposal(locks):
    raw = payload()
    raw["studio_state"].update(locks)
    p = SubtitleProject.from_dict(raw)
    cmd = make_command(p, "track")
    managed(p)
    with pytest.raises(ValueError, match="锁定"):
        timing_proposal.prepare(p, cmd)
    assert read_cue_by_id(p, "c0").start_ms == 60000


def test_stale_batch_and_invalid_receipt_are_atomic():
    p = SubtitleProject.from_dict(payload())
    cmd = make_command(p, "batch")
    managed(p)
    root = current(p)
    records, dirty = timing_proposal.prepare(p, cmd)
    cmd.before["c3"] = (0, 400)
    with pytest.raises(ValueError, match="字幕已变化"):
        timing_proposal.prepare(p, cmd)
    broken = deepcopy(records)
    next(r for r in broken if r[0] == ["cues", 3, "start_ms"])[1] = [-1]
    with pytest.raises(ValueError):
        timing_proposal.project_timing(p, [dict(delta=broken, reverse=False)], dirty)
    assert current(p) is root
    assert root.row_state("c0")[0]["words"][0]["start_ms"] == 60010
    records.append([["studio_state", "other"], [], [True]])
    assert not timing_proposal.project_timing(p, [dict(delta=records, reverse=False)], dirty)
    assert current(p) is root


def test_a_neighbour_that_gives_way_is_part_of_the_same_step():
    from tests.test_managed_recognition_project_20261207 import recognised
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    from twobyteasr.subtitle_rules.display_timing import apply_project_editorial_handoffs
    p = recognised(7)
    ensure_independent_captions(p)
    apply_project_editorial_handoffs(p)
    left = next(c for c in p.cues if c.transform.get("display_handoff"))
    successor = left.transform["display_handoff"]["successor_id"]
    right = next(c for c in p.cues if c.id == successor)
    values = {right.id: (right.start_ms + 300, right.end_ms)}
    reference = deepcopy(p)
    cmd = BatchTimingCommand(p, values)
    managed(p)
    root = current(p)
    records, dirty = timing_proposal.prepare(p, cmd)
    assert current(p) is root and root.tree.get_by_id(left.id).end_ms == left.end_ms
    BatchTimingCommand(reference, values).redo()
    assert read_cue_by_id(reference, left.id).end_ms > left.end_ms
    page = SimpleNamespace(project=p)
    field_projection.project_records(page, [dict(delta=records, reverse=False)], dirty)
    assert not vars(p)["_formal_owner"].legacy
    assert [row.to_dict() for row in current(p).tree] == sorted(
        (vars(cue) for cue in reference.cues), key=lambda row: (row["start_ms"], row["end_ms"], row["id"]))
    field_projection.project_records(page, [dict(delta=records, reverse=True)], dirty)
    assert [row.to_dict() for row in current(p).tree] == [row.to_dict() for row in root.tree]


def test_moving_captions_by_an_offset_does_not_borrow_them():
    from twobyteasr.timeline.studio_commands import set_cues_timing_offset_command
    p = SubtitleProject.from_dict(payload())
    managed(p)
    command = set_cues_timing_offset_command(p, ["c0", "c3"], 100)
    assert command.after == {"c0": (60100, 60500), "c3": tuple(t + 100 for t in command.before["c3"])}
    assert timing_proposal.prepare(p, command) is not None
    assert not vars(p)["_formal_owner"].legacy


def test_clock_proposal_does_not_read_the_other_caption_receipts(monkeypatch):
    p = SubtitleProject.from_dict(payload())
    cmd = make_command(p, "track")
    managed(p)
    root = current(p)
    lookup = type(root).row_state
    observed = set()

    def observe(self, key):
        observed.add(key)
        return lookup(self, key)

    def forbid(*args):
        pytest.fail("expanded the whole caption tree")

    monkeypatch.setattr(type(root), "row_state", observe)
    monkeypatch.setattr(type(root.tree), "__iter__", forbid)
    records, dirty = timing_proposal.prepare(p, cmd)
    assert timing_proposal.project_timing(p, [dict(delta=records, reverse=False)], dirty)
    assert observed == {"c0"}


@pytest.mark.parametrize("values", [(60050, 60900, "S00"), (60000, 60400, "S01"), (60750, 61300, "S01")])
def test_a_caption_that_overlaps_another_keeps_the_captions_managed(shell, values):
    """A trim or another speaker beside an overlap took the whole caption list: that step and every one
    after it until the next save compared and copied the project, 1-3 s each on a real one."""
    from twobyteasr.studio.studio_cue_controller import StudioCueController
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    page, _ = shell
    release(page.project)
    raw = payload()
    raw["cues"][1]["start_ms"], raw["cues"][1]["speaker_id"] = 60350, "S01"
    reference = SubtitleProject.from_dict(deepcopy(raw))
    start, end, speaker = values
    SetCueFieldsCommand(reference, "c0", dict(start_ms=start, end_ms=end, speaker_id=speaker), "x").redo()
    p = page.project = SubtitleProject.from_dict(raw)
    managed(p)
    stack = page.undo_stack = HistoryStack(page)
    core = bind(p)
    before = core.client.request("studio_snapshot")
    controller = SimpleNamespace(session=SimpleNamespace(project=p), model_changed=None)
    row = current(p).tree.get_by_id("c0")
    stack.push(StudioCueController._interval_command(controller, row, start, end, speaker, "x"))
    after = core.client.request("studio_snapshot")
    assert not vars(p)["_formal_owner"].legacy
    assert after["cues"] == json.loads(json.dumps([vars(cue) for cue in reference.cues]))
    for field in ("caption_timeline", "term_word_overrides"):
        assert after["studio_state"][field] == json.loads(json.dumps(reference.studio_state[field]))
    verify_export(p)
    stack.undo()
    assert core.client.request("studio_snapshot") == before
    stack.redo()
    assert core.client.request("studio_snapshot") == after
    assert not vars(p)["_formal_owner"].legacy
    verify_export(p)
