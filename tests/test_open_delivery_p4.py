"""A loaded document is not editable until its own reveal is delivered."""
from time import perf_counter

import pytest

from tests.test_studio_loading_edge_cases import gate_fixture
from twobyteasr.media.media_availability import apply_availability
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_readiness import StudioReadiness
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


def pending_delivery():
    gate, calls = gate_fixture()
    gate.active, gate.ready = False, True
    gate.started = perf_counter()
    gate.profile['total_ms'] = 0.
    gate.page._reclaim_window_focus = lambda: calls.append('focus')
    pending = []

    def finish_later(epoch, callback):
        gate.loading.state = 'finishing'
        pending.append(callback)
        return True

    gate.loading.complete = finish_later
    return gate, calls, pending


def replace_request(gate):
    gate.generation += 1
    gate.loading_generation = gate.loading.generation = gate.generation
    gate.loading.state, gate.loading.active = 'preparing', True
    gate.ready, gate.active = False, True


def test_offline_edit_only_after_reveal(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtCore import QObject
    from twobyteasr.studio import studio_readiness
    from twobyteasr.studio.history_drawer_ui import HistoryStack

    gate, calls, pending = pending_delivery()
    clock = [10.]
    monkeypatch.setattr(studio_readiness, 'time', SimpleNamespace(perf_counter=lambda: clock[0]))
    path = str(tmp_path / 'missing.mp4')
    project = SubtitleProject(StudioMedia(path, duration_ms=1500),
                              cues=[StudioCue('first', 0, 900, 'before')])
    project.validate()
    apply_availability(project, {path: dict(status='missing', reason='missing')})
    assert project.media_pool[0].offline
    page = QObject()
    vars(page).update(vars(gate.page))
    page.project = project
    page.timeline = QObject(page)
    gate.loading.attach_surface = lambda _: None
    gate.loading.view = SimpleNamespace(**dict.fromkeys(
        'card icon project_name bar steps_view label retry copy_error back'.split()))
    owner = SimpleNamespace(_studio_loading_session=gate.loading)
    page.window = lambda: owner
    events = []
    page._studio_trace = lambda event, **fields: events.append((event, fields))
    stack = page.undo_stack = HistoryStack(page)
    stack.memory_observer = None
    gate = StudioReadiness(page)
    gate.generation = gate.loading_generation = gate.loading.generation
    gate.path = gate.loading.path
    gate.ready = True
    gate._ready_project = lambda: project
    gate.started = clock[0]
    gate.expected_result_ref = None
    gate.on_ready = lambda: calls.append('revealed')
    gate._finish()
    assert not calls and 'editable_ms' not in gate.profile
    clock[0] = 11.
    assert gate.loading.deliver(gate.generation)
    pending.pop()()
    assert calls[0] == 'revealed'
    assert 'editable_ms' not in gate.profile, 'showing the editor is not proof of an edit'
    assert gate.profile['reveal_ms'] == 1000
    assert events[0][0] == 'STUDIO_READY_GATE' and 'editable_ms' not in events[0][1]
    other = SubtitleProject(StudioMedia(''), cues=[StudioCue('first', 0, 900, 'before')])
    clock[0] = 12.
    with pytest.raises(ValueError):
        stack.push(SetCueFieldsCommand(other, 'first', {'text': 'wrong'}, 'edit'))
    assert 'editable_ms' not in gate.profile
    clock[0] = 13.
    stack.push(SetCueFieldsCommand(project, 'first', {'text': 'after'}, 'edit'))
    assert project.cues[0].text == 'after'
    assert gate.profile['editable_ms'] == 3000
    clock[0] = 14.
    stack.undo()
    assert project.cues[0].text == 'before' and project.media_pool[0].offline
    stack.redo()
    assert project.cues[0].text == 'after'
    assert gate.profile['editable_ms'] == 3000
    assert [event for event, _ in events].count('STUDIO_FIRST_EDIT') == 1


def test_cancel_during_reveal_does_not_deliver_or_resume():
    gate, calls, pending = pending_delivery()
    gate._finish()
    StudioReadiness.cancel(gate, navigate=False)
    pending.pop()()
    assert not calls and gate.on_ready is None and 'editable_ms' not in gate.profile


def test_old_reveal_cannot_consume_a_new_ready_callback():
    gate, calls, pending = pending_delivery()
    gate._finish()
    StudioReadiness.cancel(gate, navigate=False)
    replace_request(gate)
    gate.active, gate.ready = False, True
    assert gate.loading.deliver(gate.generation)
    gate.on_ready = lambda: calls.append('new')
    pending.pop()()
    assert not calls and gate.on_ready is not None
    gate._finish()
    assert calls == ['new', 'finished', 'play', 'focus']


@pytest.mark.parametrize('during', ['callback', 'finished'])
def test_reentrant_navigation_does_not_resume_or_focus_replacement(during):
    gate, calls, pending = pending_delivery()
    def replace():
        calls.append(during)
        replace_request(gate)
    if during == 'callback':
        gate.on_ready = replace
    else:
        gate.finished.emit = replace
    gate._finish()
    assert gate.loading.deliver(gate.generation)
    pending.pop()()
    assert calls == (['callback'] if during == 'callback' else ['callback', 'finished'])


def test_replaced_project_is_not_published_under_previous_identity():
    gate, calls, pending = pending_delivery()
    old = gate.page.project
    gate._ready_project = lambda: old
    gate._finish()
    gate.page.project = object()
    assert gate.loading.deliver(gate.generation)
    pending.pop()()
    assert not calls and 'editable_ms' not in gate.profile


@pytest.mark.parametrize("late", ["before_B_delivery", "after_B_delivery"])
def test_cancel_A_then_open_B_and_receive_A_last(tmp_path, monkeypatch, late):
    from types import SimpleNamespace
    from twobyteasr.studio import studio_ui
    from twobyteasr.diagnostics import editor_diagnostics

    gate, calls, pending = pending_delivery()
    page = gate.page
    page._readiness = gate
    events = []
    diagnostics = []
    monkeypatch.setattr(studio_ui, 'GLOBAL_STUDIO_TRACE',
                        SimpleNamespace(emit=lambda name, fields: events.append((name, dict(fields)))))
    monkeypatch.setattr(editor_diagnostics, 'record',
                        lambda name, **fields: diagnostics.append((name, fields)))
    page._studio_trace = lambda name, **fields: studio_ui.SubtitleStudioPage._studio_trace(page, name, **fields)

    def note(name):
        calls.append((name, page.project.project_id, gate.generation))

    def prepare(name):
        project = SubtitleProject(StudioMedia(''), project_id=name)
        gate.path = gate.loading.path = str(tmp_path / (name + '.2byteproj'))
        page.project, gate._ready_project = project, lambda: project
        gate.profile = dict(total_ms=0.)
        gate.ready, gate.active = True, False
        gate.on_ready = lambda: note('callback-' + name)
        gate._finish()
        return project, pending.pop()

    page.video.resume_requested_playback = lambda: note('play')
    page._reclaim_window_focus = lambda: note('focus')
    gate.finished.emit = lambda: note('finished')
    a, finish_a = prepare('A')
    StudioReadiness.cancel(gate, navigate=False)
    replace_request(gate)
    b, finish_b = prepare('B')
    epoch = gate.generation
    assert gate.loading.deliver(epoch)
    if late == 'before_B_delivery':
        finish_a()
        assert not calls
    finish_b()
    gate._loaded(1, a, '')
    finish_a()
    assert page.project is b and b.project_id == 'B' and a.project_id == 'A'
    assert calls == [(action, 'B', epoch) for action in ('callback-B', 'finished', 'play', 'focus')]
    assert [(name, data['project_id']) for name, data in events] == [
        ('STUDIO_OPEN_CANCELLED', 'A'), ('STUDIO_READY_GATE', 'B')]
    assert len(diagnostics) == 1
    name, data = diagnostics[0]
    assert (name, data['project_id'], data['loading_generation']) == ('STUDIO_READY_GATE', 'B', epoch)
    assert 'editable_ms' not in data
    assert 'editable_ms' not in gate.profile
