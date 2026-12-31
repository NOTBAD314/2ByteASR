"""Directional Rust receipts, without any Python edit-command preparation."""
from dataclasses import asdict
import pickle
import os

import pytest

from scripts.verify_document_matched import fixture
from twobyteasr.projects.document_read import read_cues, read_fields
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.projects.studio_revisions import thaw_json
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.timeline.caption_revision import current
from twobyteasr.timeline.native_projection import apply_patch, supports, unsupported_reason
from twobyteasr.timeline.studio_edit_sequence import runtime_of, sequence_of


def opened(monkeypatch, size=50, clips=3, *, words=False):
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    data = fixture("movie.mp4", size, clips)
    if words:
        data["studio_state"]["caption_timeline"] = dict(version=1, instances={
            "c0": dict(text="Line 0", words=[dict(start_ms=60000, end_ms=60200, text="Line")],
                       evidence_clock_offset_ms=50, display_interval=[60000, 60400])})
    project = SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    return project


def reverse(patch):
    move = patch.get("translate")
    return dict(patch, reverse=True, rows=[[key, new, old] for key, old, new in patch["rows"]],
                translate=[sum(move), -move[1]] if move else None)


def left_cut(project, count, size):
    rows = []
    for kind, track in (("video", project.video_tracks[0]), ("audio", project.audio_tracks[0])):
        old = dict(asdict(track.clips[0]), _track=track.id)
        new = dict(old, source_in_ms=2000, timeline_out_ms=2000)
        rows.append([kind + ":" + old["id"], old, new])
    if size != 50:
        old = dict(current(project).tree[0].to_dict(), _track="S00", _receipt=None)
        rows.append(["cue:c0", old, None])
    return dict(op="ripple", translate=[2000, -2000], rows=rows,
                shifted=size - int(size != 50) + 2 * (count - 1))


def test_qw_suffix_word_clock_undo_and_pin(monkeypatch):
    project = opened(monkeypatch, words=True)
    assert supports(project, dict(op="ripple")), unsupported_reason(project, dict(op="ripple"))
    owner = vars(project)["_formal_owner"]
    before = owner.pin(project)
    original = read_fields(project, "studio_state")["caption_timeline"]["instances"]["c0"]
    patch = left_cut(project, 3, 50)
    delta = apply_patch(project, patch)
    assert read_cues(project)[0].start_ms == 58000
    assert current(project).parent is None
    assert delta.caption_revision is current(project)
    assert sequence_of(project).segments[1].timeline_in_ms == 2000
    assert runtime_of(project).segment_at(2000).id == "v1"
    assert project.audio_tracks[0].clips[1].timeline_in_ms == 2000
    receipt = read_fields(project, "studio_state")["caption_timeline"]["instances"]["c0"]
    assert receipt["display_interval"] == [58000, 58400]
    assert receipt["evidence_clock_offset_ms"] == original["evidence_clock_offset_ms"] - 2000
    assert receipt["words"][0]["start_ms"] == 58000
    after = owner.pin(project)
    assert after.cues[0].start_ms == 58000
    assert thaw_json(after.edit_sequence)["segments"][1]["timeline_in_ms"] == 2000
    assert thaw_json(after.video_tracks)[0]["clips"][1]["timeline_in_ms"] == 2000
    assert thaw_json(after.studio_state)["caption_timeline"]["instances"]["c0"] == receipt
    assert before.cues[0].start_ms == 60000
    assert thaw_json(before.edit_sequence)["segments"][1]["timeline_in_ms"] == 4000
    restored = pickle.loads(pickle.dumps(current(project)))
    assert restored.tree[0] == after.cues[0]
    assert restored.row_state("c0")[0] == receipt
    apply_patch(project, reverse(patch))
    assert read_cues(project)[0].start_ms == 60000
    assert read_fields(project, "studio_state")["caption_timeline"]["instances"]["c0"] == original
    apply_patch(project, patch)
    assert read_cues(project)[0].start_ms == 58000


def test_split_delete_and_branch(monkeypatch):
    project = opened(monkeypatch)
    rows, removal = [], []
    for kind, track in (("video", project.video_tracks[0]), ("audio", project.audio_tracks[0])):
        old = dict(asdict(track.clips[0]), _track=track.id)
        left = dict(old, source_out_ms=2000, timeline_out_ms=2000)
        right = dict(old, id=old["id"] + "-r", timeline_in_ms=2000, source_in_ms=2000)
        if kind == "video":
            right["_lineage"] = ["v0"]
        else:
            right["linked_video_clip_id"] = "v0-r"
        rows.extend([[kind + ":" + old["id"], old, left], [kind + ":" + right["id"], None, right]])
        removal.append([kind + ":" + right["id"], right, None])
    split = dict(op="split", rows=rows)
    delete = dict(op="delete", rows=removal)
    base = current(project)
    apply_patch(project, split)
    assert current(project) is base
    assert sequence_of(project).segment_lineage["v0-r"] == ["v0"]
    assert project.audio_tracks[0].clips[1].linked_video_clip_id == "v0-r"
    apply_patch(project, delete)
    assert runtime_of(project).segment_at(2000) is None
    assert "v0-r" not in sequence_of(project).segment_lineage
    apply_patch(project, reverse(delete))
    assert runtime_of(project).segment_at(2000).id == "v0-r"
    apply_patch(project, reverse(split))
    assert runtime_of(project).segment_at(2000).id == "v0"
    assert not sequence_of(project).segment_lineage


def test_large_range_not_materialized(monkeypatch):
    project = opened(monkeypatch, 10000, 5000)
    patch = left_cut(project, 5000, 10000)
    last = project.video_tracks[0].clips[-1]
    tree = current(project).tree
    def no_enumeration(self):
        raise AssertionError("full caption enumeration")
    monkeypatch.setattr(type(tree), "__iter__", no_enumeration)
    apply_patch(project, patch)
    assert project.video_tracks[0].clips[-1] is last
    assert current(project).tree.addresses is tree.addresses
    assert read_cues(project)[0].id == "c1"
    assert read_cues(project)[-1].start_ms == 19996000
    assert runtime_of(project).segment_at(19996000).id == "v4999"
    assert list(current(project).tree.query_range(0, 1000))[0].id == "c1"
    apply_patch(project, reverse(patch))
    assert read_cues(project)[0].id == "c0"
    assert read_cues(project)[-1].start_ms == 19998000


def test_reject_stale_or_partial_patch(monkeypatch):
    project = opened(monkeypatch)
    state = state_for(project)
    revision, root, seq = state.revision, current(project), sequence_of(project)
    patch = left_cut(project, 3, 50)
    with pytest.raises(ValueError, match="count"):
        apply_patch(project, dict(patch, shifted=10))
    patch["rows"][1][1]["source_in_ms"] += 1
    with pytest.raises(ValueError, match="stale"):
        apply_patch(project, patch)
    assert state.revision == revision and current(project) is root and sequence_of(project) is seq
    assert project.video_tracks[0].clips[1].timeline_in_ms == 4000
    project.audio_tracks[0].locked = True
    assert not supports(project, dict(op="ripple"))


@pytest.mark.parametrize("bound",[False,True])
def test_background_journal_preserves_shift_reversal_and_removal(monkeypatch, tmp_path,bound):
    import json
    from twobyteasr.projects.timing_journal import TimingJournal, journal_path
    from twobyteasr.timeline.managed_view import CaptionView
    project = opened(monkeypatch, 2500, 1250)
    patch = left_cut(project, 1250, 2500)
    destination = tmp_path / "edit.2byteproj"
    journal = TimingJournal(project, destination)
    if bound:
        vars(project)['_formal_owner'].rust=object()
    def forbidden(self):
        raise AssertionError("journal requested the complete native view")
    monkeypatch.setattr(CaptionView, "wire_cues", property(forbidden))
    try:
        for step in (patch, reverse(patch), patch):
            delta = apply_patch(project, step)
            journal.consume(delta)
        journal.flush(timeout=10)
        assert (journal._process is None)==bound and not journal._process_failed
    finally:
        journal.close()
    from twobyteasr.projects.timing_ranges import iter_changes
    if bound:
        raw=[json.loads(line) for line in journal_path(destination).read_text("utf8").splitlines()]
        assert len(raw)==3 and sum('seed' in r for r in raw)==1
    records=list(iter_changes(journal_path(destination)))
    assert len(records) == 7500
    assert [r["after"] for r in records if r["cue"] == "c0"] == [None, [0, 1000], None]
    assert [r["after"] for r in records if r["cue"] == "c2499"] == [
        [4996000, 4997000], [4998000, 4999000], [4996000, 4997000]]


@pytest.mark.skipif(not os.getenv("TWOBYTE_DOCUMENT_EXE"), reason="requires isolated native worker")
@pytest.mark.parametrize("op", ("split", "ripple"))
@pytest.mark.parametrize("fields", ({"text": "Changed"}, {"appearance_override": {"size": 24}}))
def test_native_worker_then_compatibility_edits(monkeypatch, tmp_path, op, fields):
    from PySide6.QtWidgets import QWidget, QApplication
    from types import SimpleNamespace
    from twobyteasr.projects.unified_document import bind, release
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    from twobyteasr.timeline.studio_selection import ClipSelection

    app = QApplication.instance() or QApplication([])
    page = QWidget()
    from twobyteasr.projects.studio_project import load_project
    import json
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    source = tmp_path / "original.2byteproj"
    source.write_text(json.dumps(fixture("movie.mp4", 50, 3)), encoding="utf8")
    project = page.project = load_project(source, apply_annotations=False)
    bind_studio_reader(project)
    page.timeline = SimpleNamespace(playhead_ms=2000, clip_selection=ClipSelection,
                                    refresh_media_graph=lambda: None, set_playhead=lambda pos: None)
    page._seek = lambda pos: None
    errors = []
    page.save_state = SimpleNamespace(setText=errors.append)
    stack = page.undo_stack = HistoryStack(page)
    session = bind(project)
    owner = vars(project)["_formal_owner"]
    try:
        assert supports(project, dict(op="ripple")), unsupported_reason(project, dict(op="ripple"))
        original = session.head
        cmd = (dict(op="split", id="video:v0", at=2000, new_id="branch") if op == "split" else
               dict(op="ripple", start=0, end=2000))
        assert stack.submit_native(session, cmd, op)
        accepted = session.head
        assert original != accepted
        session.pin(owner.pin(project))
        from twobyteasr.projects.studio_project import save_project_revision, load_project
        path, _ = save_project_revision(session.pin(owner.pin(project)), tmp_path / "reopen.2byteproj")
        reopened = load_project(path, apply_annotations=False)
        bind_studio_reader(reopened)
        restored = bind(reopened)
        try:
            assert restored.head == accepted
            apply_patch(reopened, restored.checkout(original)["patch"])
            assert read_cues(reopened)[0].start_ms == 60000
            assert runtime_of(reopened).segment_at(2000).id == "v0"
            apply_patch(reopened, restored.checkout(accepted)["patch"])
            restored.pin(vars(reopened)["_formal_owner"].pin(reopened))
        finally:
            release(reopened)
        attr, value = next(iter(fields.items()))
        stack.push(SetCueFieldsCommand(project, "c0", fields, "edit"))
        assert getattr(read_cues(project)[0], attr) == value
        stack.undo()
        assert session.head == accepted
        assert read_cues(project)[0].text == "Line 0"
        stack.undo()
        assert not errors, (errors, current(project), owner.legacy)
        assert session.head == original
        assert read_cues(project)[0].start_ms == 60000
        assert sequence_of(project).segments[0].timeline_out_ms == 4000
        stack.redo()
        assert session.head == accepted
        stack.redo()
        assert getattr(read_cues(project)[0], attr) == value
    finally:
        release(project)
        page.close()
