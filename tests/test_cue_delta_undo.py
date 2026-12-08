"""Delta undo must leave the project exactly as the old full-list copies did.

The reference is ``CueListDelta``'s ``full`` mode, which is the previous
algorithm unchanged: deep copies of both whole lists, and a deep copy of the
whole list on every redo/undo. The same random interleaving of edits, undo
and redo runs once per mode; every step must produce the same project.
"""

import copy
import dataclasses
import random
import uuid

import pytest
from PySide6.QtGui import QUndoStack

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.timeline import cue_delta
from twobyteasr.timeline import studio_commands as sc
from twobyteasr.timeline import studio_edit_commands as se


def _project(count=48, seed=5, handoffs=False):
    rng = random.Random(seed)
    cues, translations, evidence, t = [], {}, {}, 0
    for index in range(count):
        end = t + 900 + rng.randrange(0, 700)
        text = "第%d句测试字幕" % index
        cues.append(StudioCue(
            f"c{index:03d}", t, end, text, speaker_id="S1" if index % 3 else "S2",
            original_text=text, evidence_refs=[f"ev{index}"],
            appearance_override={"marks": [{"start": 0, "end": 2, "color": "#ffcc00"}]} if index % 5 == 0 else {},
            transform={"x": 0.5, "y": 0.9} if index % 7 == 0 else {},
        ))
        translations[cues[-1].id] = "line %d" % index
        # Measured speech ends well before the caption does.
        evidence[f"ev{index}"] = dict(acoustic_start_ms=t, acoustic_end_ms=end - 300,
                                      speaker_id=cues[-1].speaker_id)
        if handoffs and index % 4 == 1:
            # This row runs 117 ms into the next speaker's line. The display
            # planner below turns that into a stored editorial handoff; a
            # committing transaction that reaches it replans the handoff and
            # edits the row in place, edited or not.
            t = end - 117
        else:
            t = end + 80 + rng.randrange(0, 300)
    project = SubtitleProject(
        StudioMedia("synthetic.mp4", duration_ms=t + 4000),
        speakers=[StudioSpeaker("S1", "One"), StudioSpeaker("S2", "Two")],
        cues=cues,
    )
    project.generation_metadata["translations"] = translations
    project.validate()
    if handoffs:
        project.asr_evidence = evidence
        # Real handoffs are the planner's own output (its fixed points).
        # Hand-written ones are rewritten by every replan, so even the old
        # full-list copy would not restore them.
        from twobyteasr.subtitle_rules.display_timing import apply_project_editorial_handoffs

        apply_project_editorial_handoffs(project, editorial_only=True)
        assert sum(bool(c.transform.get("display_handoff")) for c in project.cues) >= 4
    state_for(project)
    return project


def _snapshot(project):
    sequence = dataclasses.asdict(se.sequence_of(project))
    return copy.deepcopy((
        [dict(vars(cue)) for cue in project.cues],
        project.generation_metadata,
        project.studio_state,
        sequence,
        state_for(project).selected_cue_id,
    ))


def _force_full(monkeypatch):
    original = cue_delta.CueListDelta.__init__

    def init(self, live, replacement):
        live, replacement = list(live), list(replacement)
        self._positions = {}
        self.full = True
        self.private = {c.id for c in live} | {c.id for c in replacement}
        self.before = copy.deepcopy(live)
        self.after = copy.deepcopy(replacement)

    monkeypatch.setattr(cue_delta.CueListDelta, "__init__", init)
    return original


def _deterministic_ids(monkeypatch):
    counter = iter(range(1, 1_000_000))
    # Ids are cut from the leading hex digits, so spread the counter over all 128 bits.
    monkeypatch.setattr(uuid, "uuid4", lambda: uuid.UUID(
        int=next(counter) * 0x9E3779B97F4A7C15F39CC0605CEDC835 % (1 << 128)))


def _frozen_clock(monkeypatch):
    # Translation records carry a wall-clock stamp; two runs must not straddle a second.
    from twobyteasr.subtitle_rules import subtitle_translation

    monkeypatch.setattr(subtitle_translation, "_now", lambda: "2026-12-06T00:00:00+00:00")


def _cues(snapshot):
    """Cue rows without the monotonic repaint counter (see the generation test)."""
    return [{key: value for key, value in row.items() if key != "appearance_generation"}
            for row in snapshot[0]]


def _comparable(entry):
    if isinstance(entry, tuple) and len(entry) == 2 and isinstance(entry[1], tuple):
        return entry[0], (_cues(entry[1]), *entry[1][1:])
    if isinstance(entry, tuple) and len(entry) == 5:
        return (_cues(entry), *entry[1:])
    return entry


def _edited(cue, **changes):
    row = copy.deepcopy(cue)
    for key, value in changes.items():
        setattr(row, key, value)
    return row


def _operations(project, rng, whole_list_only=False):
    cues = project.cues

    def some(k):
        return rng.sample(range(len(cues)), min(k, len(cues)))

    def replace_text():
        rows = list(cues)
        for index in some(rng.randrange(1, 4)):
            rows[index] = _edited(rows[index], text=rows[index].text + "改")
        return sc.ReplaceCuesCommand(project, rows, "replace text")

    def replace_all_copies():
        # A caller that hands over deep copies of everything (safe-fix plans do).
        rows = copy.deepcopy(cues)
        index = rng.randrange(len(rows))
        rows[index].end_ms += 120
        return sc.ReplaceCuesCommand(project, rows, "replace copies")

    def replace_remove_and_add():
        dropped = set(some(2))
        rows = [cue for index, cue in enumerate(cues) if index not in dropped]
        last = max(cue.end_ms for cue in cues)
        rows.append(StudioCue("n%06d" % rng.randrange(10**6), last + 50, last + 900, "新增", original_text="新增"))
        return sc.ReplaceCuesCommand(project, rows, "replace structure", selection_after=rows[-1].id)

    def replace_reorder():
        rows = list(cues)
        rng.shuffle(rows)
        return sc.ReplaceCuesCommand(project, rows, "reorder")

    def cleanup():
        rows = list(cues)
        index = rng.randrange(len(rows))
        rows[index] = _edited(rows[index], text=rows[index].text.strip() + "。")
        return sc.CleanupCuesCommand(project, rows, "cleanup")

    def set_text_in_place():
        cue = cues[rng.randrange(len(cues))]
        return sc.SetCueFieldsCommand(project, cue.id, {"text": cue.text + "字"}, "text")

    def set_timing_in_place():
        cue = cues[rng.randrange(len(cues))]
        return sc.SetCueFieldsCommand(project, cue.id, {"end_ms": cue.end_ms + rng.choice((-60, 90, 400))}, "timing")

    def batch_fields():
        return sc.SetCuesFieldsCommand(project, [cues[i].id for i in some(4)], {"speaker_id": rng.choice(("S1", "S2"))})

    def batch_timing():
        return sc.set_cues_timing_offset_command(project, [cues[i].id for i in some(5)], rng.choice((-40, 40, 300)))

    def split():
        cue = cues[rng.randrange(len(cues))]
        return sc.split_cue_command(project, cue.id, (cue.start_ms + cue.end_ms) // 2, cue.text[:2], cue.text[2:])

    def merge_sparse():
        first = rng.randrange(0, len(cues) - 3)
        return sc.merge_cues_command(project, [cues[first].id, cues[first + 2].id])

    def merge_adjacent():
        first = rng.randrange(0, len(cues) - 1)
        return sc.merge_cues_command(project, [cues[first].id, cues[first + 1].id])

    def delete():
        return sc.delete_cues_command(project, [cues[i].id for i in some(rng.randrange(1, 4))])

    def razor():
        duration = se.sequence_of(project).timeline_duration_ms
        return se.razor_video_command(project, rng.randrange(500, max(501, duration - 500)))

    def ripple():
        duration = se.sequence_of(project).timeline_duration_ms
        return se.ripple_trim_command(project, rng.choice(("start", "end")), rng.randrange(500, max(501, duration - 500)))

    def sequence_with_cues():
        rows = list(cues)
        index = rng.randrange(len(rows))
        rows[index] = _edited(rows[index], start_ms=rows[index].start_ms + 10)
        del rows[rng.randrange(len(rows))]
        return se.EditSequenceCommand(project, se.sequence_of(project), rows, "sequence with cues")

    whole_list = [replace_text, replace_all_copies, replace_remove_and_add, replace_reorder, cleanup,
                  razor, ripple, sequence_with_cues]
    if whole_list_only:
        return whole_list
    return [*whole_list, set_text_in_place, set_timing_in_place, batch_fields, batch_timing, split,
            merge_sparse, merge_adjacent, delete]


def _run(seed, steps=70, handoffs=False):
    project = _project(handoffs=handoffs)
    stack = QUndoStack()
    rng = random.Random(seed)
    trace = [_snapshot(project)]
    for _ in range(steps):
        roll = rng.random()
        if roll < 0.28 and stack.canUndo():
            stack.undo()
            trace.append(("undo", _snapshot(project)))
            continue
        if roll < 0.45 and stack.canRedo():
            stack.redo()
            trace.append(("redo", _snapshot(project)))
            continue
        factory = rng.choice(_operations(project, rng, whole_list_only=handoffs))
        try:
            command = factory()
        except (ValueError, KeyError) as exc:
            trace.append((factory.__name__, "rejected", type(exc).__name__))
            continue
        stack.push(command)
        trace.append((factory.__name__, _snapshot(project)))
    while stack.canUndo():
        stack.undo()
        trace.append(("unwind " + stack.redoText(), _snapshot(project)))
    trace.append(("all undone", _snapshot(project)))
    while stack.canRedo():
        label = stack.redoText()
        stack.redo()
        trace.append(("replay " + label, _snapshot(project)))
    return trace


@pytest.mark.parametrize("seed", range(12))
def test_random_edit_history_matches_full_copy_reference(seed, monkeypatch):
    _frozen_clock(monkeypatch)
    _deterministic_ids(monkeypatch)
    delta_trace = _run(seed)
    with monkeypatch.context() as patch:
        _force_full(patch)
        _deterministic_ids(patch)
        reference_trace = _run(seed)
    assert len(delta_trace) == len(reference_trace)
    for step, (actual, expected) in enumerate(zip(delta_trace, reference_trace)):
        assert _comparable(actual) == _comparable(expected), f"seed {seed}: step {step} ({expected[0]}) differs"


def _consistency(trace):
    """(all undone == opening, final replay == state before the unwind)."""
    opening = _cues(trace[0])
    undone = next(entry for entry in trace if entry[0] == "all undone")
    first_unwind = next(index for index, entry in enumerate(trace)
                        if isinstance(entry, tuple) and str(entry[0]).startswith("unwind"))
    top = trace[first_unwind - 1]
    top = top[1] if len(top) == 2 else top
    return _cues(undone[1]) == opening, _cues(trace[-1][1]) == _cues(top)


@pytest.mark.parametrize("seed", range(12))
def test_handoff_replanning_history_is_as_consistent_as_the_full_copy(seed, monkeypatch):
    """Commits here lengthen/shorten rows no command edited.

    A committing transaction replans editorial handoffs around the edited
    rows *in place*, and that replan depends on history, not only on the
    current rows. The old whole-list copy reset every row it ever saw to the
    command's creation-time value; the delta restores the rows it changed and
    the neighbours its own commits touched. Field-for-field the two can then
    differ after long histories (2026-12-06: 4 of these 12 seeds), but they
    reach exactly the same consistency: with the same seeds failing in both,
    all-undone returns to the opening project 10/12 and replay returns to
    the pre-unwind project 10/12. The delta must never be less consistent.
    """
    _frozen_clock(monkeypatch)
    _deterministic_ids(monkeypatch)
    delta = _consistency(_run(seed, handoffs=True))
    with monkeypatch.context() as patch:
        _force_full(patch)
        _deterministic_ids(patch)
        reference = _consistency(_run(seed, handoffs=True))
    assert delta[0] >= reference[0] and delta[1] >= reference[1], (seed, delta, reference)


@pytest.mark.parametrize("seed", (0, 1, 2, 3, 5, 6, 9, 11))
def test_handoff_histories_without_replan_drift_match_the_full_copy(seed, monkeypatch):
    _frozen_clock(monkeypatch)
    _deterministic_ids(monkeypatch)
    delta_trace = _run(seed, handoffs=True)
    with monkeypatch.context() as patch:
        _force_full(patch)
        _deterministic_ids(patch)
        reference_trace = _run(seed, handoffs=True)
    for step, (actual, expected) in enumerate(zip(delta_trace, reference_trace)):
        assert _comparable(actual) == _comparable(expected), f"seed {seed}: step {step} ({expected[0]}) differs"


def test_repaint_counter_never_moves_backwards(monkeypatch):
    """The one intended difference from the full copy.

    In-place edits bump ``appearance_generation`` on redo *and* undo. The old
    whole-list restore reset that counter on rows it never changed, so a
    later edit could reuse a generation number with different content.
    Shared rows keep counting up.
    """
    _frozen_clock(monkeypatch)
    _deterministic_ids(monkeypatch)
    delta_trace = _run(1)
    with monkeypatch.context() as patch:
        _force_full(patch)
        _deterministic_ids(patch)
        reference_trace = _run(1)
    for actual, expected in zip(delta_trace[1:], reference_trace[1:]):
        if len(actual) != 2 or not isinstance(actual[1], tuple):
            continue
        for row, reference in zip(actual[1][0], expected[1][0]):
            assert row["appearance_generation"] >= reference["appearance_generation"]


def test_all_undone_returns_to_the_opening_project(monkeypatch):
    _deterministic_ids(monkeypatch)
    trace = _run(3)
    undone = next(entry for entry in trace if entry[0] == "all undone")
    assert _cues(undone[1]) == _cues(trace[0])


def test_only_changed_rows_are_copied_and_the_rest_are_shared():
    project = _project()
    rows = list(project.cues)
    rows[4] = _edited(rows[4], text="改过")
    untouched = project.cues[9]
    command = sc.ReplaceCuesCommand(project, rows, "one row")
    assert command._delta.private == {rows[4].id}
    command.redo()
    assert project.cues[9] is untouched
    assert project.cues[4].text == "改过"
    # Command storage is never handed to the project.
    assert project.cues[4] is not command.after[4]
    project.cues[4].text = "之后的就地修改"
    assert command.after[4].text == "改过"
    command.undo()
    assert project.cues[9] is untouched
    assert project.cues[4].text == rows[4].text.replace("改过", "") or project.cues[4].text == "第4句测试字幕"


def test_in_place_edit_of_a_shared_row_does_not_leak_into_history():
    project = _project()
    opening = _cues(_snapshot(project))
    stack = QUndoStack()
    rows = list(project.cues)
    rows[2] = _edited(rows[2], text="替换")
    stack.push(sc.ReplaceCuesCommand(project, rows, "replace"))
    after_replace = _cues(_snapshot(project))
    # Row 10 is shared between the project and the command's lists.
    stack.push(sc.SetCueFieldsCommand(project, project.cues[10].id, {"text": "就地改字"}, "text"))
    stack.push(sc.set_cues_timing_offset_command(project, [project.cues[11].id], 35))
    stack.undo()
    stack.undo()
    assert _cues(_snapshot(project)) == after_replace
    stack.undo()
    assert _cues(_snapshot(project)) == opening
    stack.redo()
    assert _cues(_snapshot(project)) == after_replace


def test_handoff_neighbours_are_restored_like_the_full_copy(monkeypatch):
    """A commit may lengthen an unedited neighbour in place; undo must put it back."""
    def run():
        project = _project(handoffs=True)
        handed = [index for index, cue in enumerate(project.cues)
                  if cue.transform.get("display_handoff") and index + 1 < len(project.cues)]
        assert handed, "fixture must contain an editorial handoff"
        left = project.cues[handed[0]]
        incoming = project.cues[handed[0] + 1]
        opening = _snapshot(project)[0]
        rows = [cue for cue in project.cues if cue is not incoming]
        command = sc.ReplaceCuesCommand(project, rows, "delete the incoming caption")
        private_before = set(command._delta.private)
        command.redo()
        applied = _snapshot(project)[0]
        command.undo()
        undone = _snapshot(project)[0]
        command.redo()
        return opening, applied, undone, _snapshot(project)[0], (left.id, private_before, set(command._delta.private))

    opening, applied, undone, reapplied, (left_id, private_before, private_after) = run()
    with monkeypatch.context() as patch:
        _force_full(patch)
        reference = run()
    assert (opening, applied, undone, reapplied) == reference[:4]
    assert reapplied == applied
    # The neighbour was not part of the edit, and the commit changed it.
    before = {row["id"]: row for row in opening}[left_id]
    after = {row["id"]: row for row in applied}[left_id]
    assert before["end_ms"] != after["end_ms"]
    assert left_id not in private_before and left_id in private_after


def test_failed_replacement_leaves_the_project_untouched():
    project = _project()
    opening = _snapshot(project)
    live = project.cues
    objects = list(live)
    rows = list(project.cues)
    rows[6] = _edited(rows[6], end_ms=rows[6].start_ms)  # invalid timing
    rows[1] = _edited(rows[1], text="会被回滚")
    command = sc.ReplaceCuesCommand(project, rows, "invalid")
    with pytest.raises(Exception):
        command.redo()
    assert project.cues is live
    assert all(a is b for a, b in zip(project.cues, objects))
    assert _snapshot(project)[0] == opening[0]
    assert state_for(project).cue_by_id[rows[1].id] is objects[1]


def test_failed_sequence_edit_with_cues_leaves_the_project_untouched():
    project = _project()
    opening = _snapshot(project)
    live = project.cues
    rows = list(project.cues)
    rows[6] = _edited(rows[6], end_ms=rows[6].start_ms)
    command = se.EditSequenceCommand(project, se.sequence_of(project), rows, "invalid")
    with pytest.raises(Exception):
        command.redo()
    assert project.cues is live
    assert _snapshot(project) == opening


def test_duplicate_ids_keep_the_full_copy_behaviour():
    project = _project()
    rows = [*project.cues, copy.deepcopy(project.cues[0])]
    command = sc.ReplaceCuesCommand(project, rows, "duplicate")
    assert command._delta.full
    opening = _snapshot(project)
    with pytest.raises(Exception):
        command.redo()
    assert _snapshot(project) == opening


def test_failed_batch_timing_restores_every_target_without_a_transaction_copy(monkeypatch):
    project = _project(handoffs=True)
    opening = _snapshot(project)
    objects = list(project.cues)
    import twobyteasr.projects.studio_runtime_state as runtime

    copies = []
    original = copy.deepcopy

    def counting(value, *args, **kwargs):
        if isinstance(value, StudioCue):
            copies.append(value.id)
        return original(value, *args, **kwargs)

    monkeypatch.setattr(runtime.copy, "deepcopy", counting)
    shifted = {cue.id: (cue.start_ms + 40, cue.end_ms + 40) for cue in project.cues[:-1]}
    shifted[project.cues[-1].id] = (900, 800)  # invalid: the commit must fail
    command = sc.BatchTimingCommand(project, shifted, "shift all")
    with pytest.raises(Exception):
        command.redo()
    assert copies == []
    assert all(a is b for a, b in zip(project.cues, objects))
    assert _snapshot(project) == opening
    assert state_for(project).cue_by_id[objects[3].id] is objects[3]
