"""Faults at the full Studio writer boundary. Disposable copies, offline worker only."""
import json
import time
from types import SimpleNamespace

import pytest

from tests.test_studio_manual_save import drain
from tests.test_unified_background import studio
from twobyteasr.projects.document_read import read_cues
from twobyteasr.projects.studio_project import load_project
from twobyteasr.projects.unified_background import capture_background
from twobyteasr.projects.unified_document import bind, release
from twobyteasr.studio.history_drawer_ui import journal


@pytest.mark.parametrize("key", ["cue_list_text_layer", "loudness_target"])
def test_ui_preference_saved_after_native_cut_can_reopen(studio, key):
    page, project, core = studio
    if key == "cue_list_text_layer":
        from twobyteasr.studio.studio_bilingual import set_cue_list_text_layer
        page.cue_model = SimpleNamespace(set_text_layer=lambda *a, **kw: None)
        set_cue_list_text_layer(page, "translation")
        value = "translation"
    else:
        from twobyteasr.studio.project_loudness_panel import ProjectLoudnessPanel
        panel = SimpleNamespace(page=page, project=project, current=lambda: True, _sync_destinations=lambda: None,
                                refresh_values=lambda: None)
        ProjectLoudnessPanel.target_changed(panel, -16.5)
        value = -16.5
    page.save()
    drain(page)
    assert not page.errors and page.undo_stack.isClean()
    copy = load_project(page.session.project_path, apply_annotations=False)
    try:
        assert copy.studio_state[key] == value
        assert bind(copy).head == core.head
    finally:
        release(copy)


def test_failed_undo_keeps_rust_and_display_at_confirmed_head(studio, monkeypatch):
    page, project, core = studio
    head = core.head

    def fail(*args, **kwargs):
        raise RuntimeError("injected projection failure")

    with monkeypatch.context() as fault:
        fault.setattr("twobyteasr.timeline.native_projection.apply_patch", fail)
        page.undo_stack.undo()
    assert page.undo_stack.index() == 1
    assert core.head == journal(project)["head"] == head
    assert read_cues(project)[0].start_ms == 58000
    page.undo_stack.undo()
    assert core.head == journal(project)["head"] == "root"
    assert read_cues(project)[0].start_ms == 60000


def test_undo_without_any_worker_never_cleans_or_advances_disk(studio, monkeypatch):
    from twobyteasr.projects import unified_document
    monkeypatch.setattr(unified_document, 'RESTARTS', 0)      # with one, tests/test_unified_worker_loss.py
    page, project, core = studio
    head = core.head
    target = page.session.project_path
    previous = target.read_bytes()
    core.client.proc.kill()
    core.client.proc.wait(timeout=3)
    page.undo_stack.undo()
    assert page.undo_stack.index() == 1 and not page.undo_stack.isClean()
    assert core.head == journal(project)["head"] == head
    assert read_cues(project)[0].start_ms == 58000
    replies = []
    page.project_controller.save(on_finished=lambda path, error: replies.append((path, error)))
    drain(page)
    assert len(replies) == 1 and replies[0][0] is None and replies[0][1]
    assert target.read_bytes() == previous and not page.undo_stack.isClean()


def test_library_rename_preserves_native_anchor(studio, tmp_path, monkeypatch):
    from twobyteasr.studio import studio_hub
    page, _, core = studio
    page.save()
    drain(page)
    assert not page.errors and page.undo_stack.isClean()
    path = tmp_path / "library.2byteproj"
    path.write_bytes(page.session.project_path.read_bytes())
    monkeypatch.setattr(studio_hub.QInputDialog, "getText", lambda *a, **kw: ("renamed", True))
    page._refresh_studio_empty_state = lambda: None
    actions = tuple(object() for _ in range(5))
    studio_hub.StudioHubMixin._run_recent_action(page, path, actions[1], actions)
    copy = load_project(path, apply_annotations=False)
    try:
        assert copy.studio_state["project_name"] == "renamed"
        # The new name is a step of its own on top of the last one.
        head = bind(copy).head
        assert copy.studio_state["editor_branch_journal_v1"]["nodes"][head]["parent"] == core.head
    finally:
        release(copy)


def test_uncommitted_render_field_must_not_publish_a_broken_anchor(studio):
    page, project, core = studio
    before = page.session.project_path.read_bytes()
    project.render_settings["unaccepted_compatibility_field"] = 123
    page.save()
    drain(page)
    if page.errors:
        assert not page.undo_stack.isClean() and page.session.project_path.read_bytes() == before
        return
    copy = load_project(page.session.project_path, apply_annotations=False)
    try:
        assert bind(copy).head == core.head
    finally:
        release(copy)


def _published_path(ticket):
    until = time.monotonic() + 3
    while ticket._ready() is None and time.monotonic() < until:
        time.sleep(.005)
    assert ticket._ready()
    return ticket._path / "revision.json"


def test_corrupted_media_ticket_refused_before_formal_write(studio):
    page, _, core = studio
    before = page.session.project_path.read_bytes()
    ticket = core.freeze(storage=True)
    path = _published_path(ticket)
    raw = bytearray(path.read_bytes())
    raw[40] ^= 1
    path.write_bytes(raw)
    page.save()
    drain(page)
    assert page.errors and not page.undo_stack.isClean()
    assert page.session.project_path.read_bytes() == before


def test_worker_dies_after_ticket_ack_before_publication(studio, monkeypatch):
    from twobyteasr.projects import unified_document
    page, project, core = studio
    recovery = capture_background(page, project, 1, storage=True)
    qc = capture_background(page, project, 1, qc=True)
    assert recovery.ticket is qc.ticket
    # Make the lost-publication race deterministic without sleeping through
    # a real timeout. Only this run's private worker and ticket are affected.
    path = _published_path(recovery.ticket)
    path.rename(path.with_suffix(".lost"))
    core.client.proc.kill()
    core.client.proc.wait(timeout=3)
    clock = iter(range(200))
    monkeypatch.setattr(unified_document, "time", SimpleNamespace(
        monotonic=lambda: next(clock), sleep=lambda delay: None, perf_counter=time.perf_counter))
    for revision in (recovery, qc):
        with pytest.raises((RuntimeError, OSError)) as failure:
            revision.resolve(qc=revision is qc)
        assert not isinstance(failure.value, TimeoutError)
    assert next(clock) < 10


def test_completed_ticket_still_reads_after_worker_death(studio):
    page, project, core = studio
    recovery = capture_background(page, project, 1)
    _published_path(recovery.ticket)
    core.client.proc.kill()
    core.client.proc.wait(timeout=3)
    assert recovery.resolve().cues[0].start_ms == 58000


def test_stale_qc_detects_even_a_return_to_same_head(studio):
    page, project, core = studio
    revision = capture_background(page, project, 1, qc=True)
    page.undo_stack.undo()
    page.undo_stack.redo()
    assert core.head == revision.stamp.head
    assert not revision.current(project)
    assert revision.resolve(qc=True).cues[0].start_ms == 58000


def test_native_then_typing_undo_and_new_branch_survives_reopen(studio):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    page, project, core = studio
    stack = page.undo_stack
    stack.push(SetCueFieldsCommand(project, "c0", {"text": "left"}, "Edit"))
    first = core.head
    stack.undo()
    assert read_cues(project)[0].text == "Line 0"
    stack.push(SetCueFieldsCommand(project, "c0", {"text": "right"}, "Edit"))
    page.save()
    drain(page)
    assert not page.errors and stack.isClean()
    copy = load_project(page.session.project_path, apply_annotations=False)
    try:
        assert copy.cues[0].text == "right"
        restored = bind(copy)
        assert restored.head == core.head
        restored.checkout(first)
        assert restored.client.request("studio_snapshot")["cues"][0]["text"] == "left"
    finally:
        release(copy)


def test_native_then_lock_rejects_suffix_shift_and_survives_reopen(studio):
    from twobyteasr.studio.unified_caption_lock import _SetCaptionLocks
    page, project, core = studio
    speaker = read_cues(project)[0].speaker_id
    page.undo_stack.push(_SetCaptionLocks(project, None, {speaker}, True))
    before = core.client.request("studio_snapshot")
    assert before["studio_state"]["locked_speakers"] == [speaker]
    with pytest.raises(RuntimeError, match="lock"):
        core.client.request("studio_native", parent=core.head, target="refused",
                            command={"op": "ripple", "start": 0, "end": 500})
    assert core.client.request("studio_snapshot") == before
    page.save()
    drain(page)
    assert not page.errors and page.undo_stack.isClean()
    copy = load_project(page.session.project_path, apply_annotations=False)
    try:
        assert bind(copy).head == core.head
        assert copy.studio_state["locked_speakers"] == [speaker]
    finally:
        release(copy)
