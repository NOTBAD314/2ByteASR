"""The Rust worker dies or stops answering. Accepted work stays, unconfirmed work is never adopted, nothing is lost."""
from __future__ import annotations

import time
from types import SimpleNamespace
from uuid import uuid4

import psutil
import pytest

from tests.test_studio_manual_save import drain
from tests.test_unified_background import studio
from twobyteasr.projects import unified_document as unified
from twobyteasr.projects.document_read import read_cues
from twobyteasr.projects.studio_project import load_project
from twobyteasr.projects.unified_background import capture_background, capture_recovery
from twobyteasr.studio import native_intent
from twobyteasr.studio.document_client import WorkerBusy, WorkerLost


def kill(core):
    core.client.proc.kill()
    core.client.proc.wait(timeout=5)


def split(page, at):
    clip = next(c for c in page.project.video_tracks[0].clips if c.timeline_in_ms < at < c.timeline_out_ms)
    command = dict(op='split', id=f'video:{clip.id}', at=at, new_id='clip-'+uuid4().hex)
    return native_intent.push(page, command, 'split')


def rust_rows(core, kind='video'):
    return sorted((r['start'], r['end'], r['source']) for r in
                  core.client.request('range', kind=kind, start=0, end=10**9))


def shown(page):
    return sorted((c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms) for c in page.project.video_tracks[0].clips)


def edit_text(page, key, text):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    page.undo_stack.push(SetCueFieldsCommand(page.project, key, {'text': text}, 'text'))


def first(project):
    return next(iter(read_cues(project))).id


def text_of(rows, key):
    return next(row.text for row in rows if row.id == key)


def test_an_edit_after_the_worker_died_is_taken_and_history_still_leads_back(studio):
    page, project, core = studio
    assert split(page, 1000)
    before, pid, head = shown(page), core.client.proc.pid, core.head
    kill(core)
    assert core.lost
    assert split(page, 3000), page.errors
    assert not core.lost and core.client.proc.pid != pid and core.head != head
    assert shown(page) == rust_rows(core) and len(shown(page)) == len(before)+1
    page.undo_stack.undo()
    assert shown(page) == before == rust_rows(core)
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert core.head == 'root' and shown(page) == rust_rows(core)
    for _ in range(3):
        page.undo_stack.redo()
    assert len(shown(page)) == len(before)+1 and shown(page) == rust_rows(core)
    page.save()
    drain(page)
    assert not page.errors and page.undo_stack.isClean()
    saved = load_project(page.session.project_path)
    try:
        assert unified.bind(saved).head == core.head
    finally:
        unified.release(saved)


@pytest.mark.parametrize('native', [True, False])
def test_an_edit_that_was_on_its_way_is_applied_exactly_once(studio, monkeypatch, native):
    page, project, core = studio
    client, original, seen = core.client, core.client.request, []

    def dies(op, **data):
        if op in ('studio_native', 'studio_edit') and not seen:
            seen.append(original(op, **data))           # Rust did it, but nobody heard of it
            kill(core)
            client._failed = True
            raise WorkerLost('Document process closed')
        return original(op, **data)
    monkeypatch.setattr(client, 'request', dies)
    before, key = shown(page), first(project)
    if native:
        assert split(page, 1000), page.errors
        assert len(shown(page)) == len(before)+1
    else:
        edit_text(page, key, '改過一次')
        assert text_of(read_cues(project), key) == '改過一次'
    assert seen and core.client is not client
    assert shown(page) == rust_rows(core)
    assert core.client.request('get', id=f'cue:{key}')['text'] == text_of(read_cues(project), key)
    page.undo_stack.undo()
    assert shown(page) == before == rust_rows(core) and text_of(read_cues(project), key) != '改過一次'
    page.save()
    drain(page)
    assert not page.errors


def test_undo_survives_a_worker_that_dies_under_it(studio, monkeypatch):
    page, project, core = studio
    before = shown(page)
    assert split(page, 1000)
    client, original, seen = core.client, core.client.request, []

    def dies(op, **data):
        if op == 'studio_checkout' and not seen:
            seen.append(original(op, **data))
            kill(core)
            client._failed = True
            raise WorkerLost('Document process closed')
        return original(op, **data)
    monkeypatch.setattr(client, 'request', dies)
    page.undo_stack.undo()
    assert seen and shown(page) == before == rust_rows(core)
    assert page.undo_stack._confirmed_index == page.undo_stack.index()
    page.undo_stack.redo()
    assert len(shown(page)) == len(before)+1 and shown(page) == rust_rows(core)


def test_a_worker_that_does_not_answer_is_replaced_and_the_edit_goes_through(studio, monkeypatch):
    page, project, core = studio
    client, wait = core.client, core.client._reply
    monkeypatch.setattr(client, '_reply', lambda seconds: wait(min(seconds, .2)))
    process = psutil.Process(client.proc.pid)
    process.suspend()
    assert split(page, 1000), page.errors
    assert core.client is not client and not psutil.pid_exists(client.proc.pid)
    assert shown(page) == rust_rows(core)


def test_playback_never_waits_for_a_slow_worker_and_keeps_it(studio):
    page, project, core = studio
    client, process = core.client, psutil.Process(core.client.proc.pid)
    process.suspend()
    try:
        started = time.perf_counter()
        with pytest.raises(WorkerBusy):
            client.request('playback', at=1000, within=.1)
        assert time.perf_counter()-started < 1
        started = time.perf_counter()
        for at in range(50):
            with pytest.raises(WorkerBusy):
                client.request('playback', at=at, within=.1)
        assert time.perf_counter()-started < .1
    finally:
        process.resume()
    # The late answer belongs to the old question. Nothing after it is mixed up, and no work was thrown away.
    assert client.request('playback', at=2500)['at'] == 2500
    assert split(page, 1000)
    assert core.client is client and shown(page) == rust_rows(core)


def test_a_new_worker_never_adopts_what_was_not_accepted(studio, monkeypatch):
    page, project, core = studio
    notes, note = [], core.note
    monkeypatch.setattr(core, 'note', lambda op, **data: (notes.append((op, data)), note(op, **data)))
    key, accepted = project.cues[1].id, project.cues[1].text
    project.cues[1].text = '沒有交給 Rust 的字'
    other = project.cues[2].id
    kill(core)
    edit_text(page, other, '這一句交給 Rust')
    assert core.client.request('get', id=f'cue:{key}')['text'] == accepted
    assert core.client.request('get', id=f'cue:{other}')['text'] == '這一句交給 Rust'
    beyond = next(data['unpublished'] for op, data in notes if op == 'worker_restarted')
    # The rest is the edit that was being sent: it is reported, and then accepted by being sent again.
    assert beyond['paths'][0] == ['cues', 1, 'text']
    assert all(p[:2] == ['cues', 2] or p[0] == 'studio_state' for p in beyond['paths'][1:]), beyond
    formal = page.session.project_path.read_bytes()
    page.save()
    drain(page)
    assert page.errors and not page.undo_stack.isClean() and page.session.project_path.read_bytes() == formal


def test_a_save_asked_for_after_the_worker_died(studio):
    page, project, core = studio
    assert split(page, 1000)
    kill(core)
    page.save()
    drain(page)
    assert not page.errors and page.undo_stack.isClean()
    assert len(load_project(page.session.project_path).video_tracks[0].clips) == len(shown(page))


def test_a_ticket_of_the_lost_worker_is_not_used_again(studio):
    page, project, core = studio
    first = core.freeze(storage=True)
    first.read()
    kill(core)
    core._restart()
    second = core.freeze(storage=True)
    assert second is not first and second.head == first.head
    second.read()


def test_a_step_the_window_could_not_show_is_taken_back_with_the_worker(studio, monkeypatch):
    page, project, core = studio
    before, head, client = shown(page), core.head, core.client
    monkeypatch.setattr(native_intent, 'project_patch', lambda *a, **k: (_ for _ in ()).throw(ValueError('no room')))
    monkeypatch.setattr(core, 'abort_projection', lambda *a: (_ for _ in ()).throw(RuntimeError('refused')))
    with pytest.raises(ValueError):
        split(page, 1000)
    monkeypatch.undo()
    assert core.lost and shown(page) == before
    monkeypatch.setattr(native_intent, 'refresh', lambda *a, **k: None)
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    assert split(page, 1000), page.errors
    assert core.client is not client and not core.broken and shown(page) == rust_rows(core)
    page.undo_stack.undo()
    assert core.head == head and shown(page) == before


def test_a_worker_that_keeps_dying_is_reported_and_the_screen_is_kept(studio, tmp_path):
    from twobyteasr.projects.persistence_queue import SaveRequest
    from twobyteasr.projects.project_dirty_guard import ProjectDirtyGuard
    from twobyteasr.projects.studio_project import save_autosave_revision, session_autosave_path
    page, project, core = studio
    for _ in range(unified.RESTARTS):
        kill(core)
        assert core.freeze().read()
    assert split(page, 1000)
    edit_text(page, first(project), '最後打的字')
    kill(core)
    with pytest.raises(WorkerLost):
        capture_background(page, project, 9, storage=True)
    formal = page.session.project_path.read_bytes()
    page.save()
    drain(page)
    assert '保存准备失败' in page.save_state.text() and page.session.project_path.read_bytes() == formal
    session = uuid4().hex
    revision = capture_recovery(page, project, 9)
    target, _ = save_autosave_revision(revision, page.session.project_path, session_id=session)
    # 「不保存」 cannot mean "throw the work away" while nothing can be saved.
    guard = ProjectDirtyGuard(SimpleNamespace(project=project, project_path=page.session.project_path,
                                              _autosave_session_id=session))
    guard._discard_autosaves()
    assert target == session_autosave_path(project.project_id, page.session.project_path, session) and target.is_file()
    kept = load_project(target)
    assert text_of(kept.cues, first(project)) == '最後打的字'
    assert len(kept.video_tracks[0].clips) == len(shown(page))
    # Once the short run of failures is over, the next edit tries again.
    core._restarts.clear()
    assert split(page, 3000), page.errors
    assert not core.lost and shown(page) == rust_rows(core)
    guard._discard_autosaves()
    assert not target.exists()
