"""Rejections must leave both the project and any last good recovery unchanged."""
import pytest

from tests.test_studio_manual_save import drain
from tests.test_unified_background import studio
from twobyteasr.caption_style.bilingual_layout import BilingualSettings
from twobyteasr.diagnostics.save_trace import SaveTrace
from twobyteasr.projects.persistence_queue import SaveRequest, queue_for
from twobyteasr.projects.unified_background import capture_recovery
from twobyteasr.projects.unified_document import verify_export
from twobyteasr.projects.unified_storage import save_shutdown_recovery
from twobyteasr.studio.studio_bilingual import SetBilingualDisplayCommand


@pytest.mark.parametrize('route', ['shutdown', 'queue'])
def test_recovery_cannot_replace_a_verified_copy_with_rejected_media(studio, route):
    page, project, core = studio
    path = page.session.project_path
    good, _ = save_shutdown_recovery(capture_recovery(page, project, 1), path, 'audit')
    original, formal = good.read_bytes(), path.read_bytes()
    project.video_tracks[0].clips[0].transform.scale_x = 1.17
    snapshot = capture_recovery(page, project, 2)
    if route == 'shutdown':
        with pytest.raises(RuntimeError, match='video_tracks'):
            save_shutdown_recovery(snapshot, path, 'audit')
    else:
        outcomes = []
        queue_for(page).submit(SaveRequest('recovery', snapshot, path, SaveTrace(),
                                          session_id='audit'), outcomes.append)
        drain(page)
        assert 'video_tracks' in str(outcomes[0].error)
    assert good.read_bytes() == original
    assert path.read_bytes() == formal


def test_rust_rejects_stale_step_even_if_compatibility_undo_does_nothing(studio):
    page, project, core = studio
    stack = page.undo_stack
    head, steps = core.head, stack.index()

    class StaleDisplay(SetBilingualDisplayCommand):
        def journal_delta(self, project, changes):
            return [[['cues', 1, 'text'], ['stale'], ['foreign']]]

        def undo(self):
            pass

    stack.beginMacro('batch')
    stack.push(StaleDisplay(project, BilingualSettings(mode='bilingual')))
    with pytest.raises(RuntimeError, match='conflict'):
        stack.endMacro()
    assert core.head == head and stack.index() == steps
    assert 'bilingual' not in project.studio_state
    verify_export(project)


def test_compatibility_capture_cannot_omit_the_active_stack(studio):
    from types import SimpleNamespace
    from twobyteasr.projects.studio_save import capture_manual_save
    page, project, _ = studio
    page.undo_stack.beginMacro('batch')
    try:
        for capture in (capture_recovery, capture_manual_save):
            with pytest.raises(RuntimeError, match='事务提交前'):
                capture(SimpleNamespace(), project, 2)
    finally:
        page.undo_stack.endMacro()


def test_bad_receipt_is_not_a_worker_outage(studio):
    import time
    page, project, core = studio
    path = page.session.project_path
    good, _ = save_shutdown_recovery(capture_recovery(page, project, 1), path, 'audit')
    original = good.read_bytes()
    snapshot = capture_recovery(page, project, 2)
    ticket = snapshot.ticket
    until = time.monotonic() + 5
    while ticket._ready() is None and time.monotonic() < until:
        time.sleep(.005)
    assert ticket._ready() is not None
    (ticket._path / 'sha256').write_text('0' * 64, encoding='ascii')
    with pytest.raises(RuntimeError, match='校验'):
        save_shutdown_recovery(snapshot, path, 'audit')
    assert good.read_bytes() == original


def test_macro_cannot_commit_any_step_after_one_command_failed(studio):
    page, project, core = studio
    stack = page.undo_stack
    head, steps = core.head, stack.index()

    class BadDisplay(SetBilingualDisplayCommand):
        def redo(self):
            raise RuntimeError('invalid command')

    stack.beginMacro('batch')
    with pytest.raises(RuntimeError, match='invalid command'):
        stack.push(BadDisplay(project, BilingualSettings(mode='bilingual')))
    stack.push(SetBilingualDisplayCommand(project, BilingualSettings(mode='bilingual')))
    stack.endMacro()
    assert core.head == head and stack.index() == steps
    assert 'bilingual' not in project.studio_state
    verify_export(project)


@pytest.mark.parametrize('fault', ['prepare', 'obsolete', 'accepted'])
def test_compatibility_macro_frees_before_image_and_rejects_partial_steps(studio, fault):
    page, project, core = studio
    stack, head = page.undo_stack, core.head

    class InvalidDisplay(SetBilingualDisplayCommand):
        def journal_before(self, project):
            if fault == 'prepare':
                raise RuntimeError('stale input')

        def redo(self):
            self.setObsolete(True)

    stack.beginMacro('batch')
    stack.push(SetBilingualDisplayCommand(project, BilingualSettings(mode='bilingual')))
    if fault == 'prepare':
        with pytest.raises(RuntimeError, match='stale input'):
            stack.push(InvalidDisplay(project, BilingualSettings()))
    elif fault == 'obsolete':
        stack.push(InvalidDisplay(project, BilingualSettings()))
    stack.endMacro()
    assert stack._stage_start is None
    assert (core.head != head) == (fault == 'accepted')
    assert ('bilingual' in project.studio_state) == (fault == 'accepted')
    verify_export(project)


@pytest.mark.parametrize('race', ['existing', 'created', 'switched', 'new'])
def test_save_as_publishes_only_to_a_fresh_destination(studio, tmp_path, monkeypatch, race):
    from PySide6.QtWidgets import QFileDialog
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.projects.unified_document import FrozenTicket
    page, project, core = studio
    original = page.session.project_path
    preserved = original.read_bytes()
    target = tmp_path / 'copy.2byteproj'
    page.session.project_path = None
    read = FrozenTicket.read

    def choose(*_):
        if race == 'existing':
            target.write_bytes(preserved)
        if race == 'switched':
            page.session.generation += 1
        return str(target), ''

    def late(ticket):
        if race == 'created':
            target.write_bytes(preserved)
        return read(ticket)

    monkeypatch.setattr(QFileDialog, 'getSaveFileName', choose)
    monkeypatch.setattr(FrozenTicket, 'read', late)
    page.save()
    drain(page)
    assert original.read_bytes() == preserved
    if race == 'new':
        assert page.session.project_path == target and page.undo_stack.isClean()
        assert target.read_bytes().startswith(b'2BYTES01')
        assert load_project(target).cues[0].start_ms == 58000
    else:
        assert page.session.project_path is None and not page.undo_stack.isClean()
        if race == 'switched':
            assert not target.exists()
        else:
            assert target.read_bytes() == preserved
