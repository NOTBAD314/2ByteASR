"""Studio track header clicks, including the grouped row, on a real isolated Rust session."""
import os

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.projects.unified_document import bind, release
from twobyteasr.recognition.speaker_roles import decide
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.studio.studio_track_header import button_rect
from twobyteasr.studio.unified_caption_lock import install
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


@pytest.fixture
def desk(monkeypatch):
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('Use unified_sandbox with Rust worker')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    ids = ['S00', 'S01', 'S02']
    project = page.project = SubtitleProject(StudioMedia('test.mp4', duration_ms=4000, width=320, height=180),
        cues=[StudioCue(str(i), i * 1000, i * 1000 + 900, 'text', speaker_id=s) for i, s in enumerate(ids)],
        speakers=[StudioSpeaker(s) for s in ids])
    project.validate()
    project.studio_state['speaker_roles'] = decide(project, manual={
        'S00': 'main', 'S01': 'secondary', 'S02': 'secondary'}, expanded=False)
    page.undo_stack = HistoryStack(page)
    timeline = page.timeline = WaveformTimeline()
    timeline._fx_page = page
    timeline.resize(1100, 600)
    timeline.set_project(project)
    timeline.thumbnail_requests_enabled = False
    page.saved = []
    page._schedule_autosave = lambda: page.saved.append(set(timeline.locked_speakers))
    install(page)
    try:
        yield page
    finally:
        release(project)
        page.undo_stack.clear()
        timeline.close()
        page.close()
        app.processEvents()


def click(page, kind='speaker'):
    timeline = page.timeline
    row = next(rect for role, _, rect in timeline._row_layout()[3] if role == kind)
    point = button_rect('subtitle', 'lock', row).center().toPoint()
    QTest.mouseClick(timeline, Qt.LeftButton, pos=point)


def check(page, core, expected):
    from twobyteasr.projects.studio_revisions import thaw_json
    from twobyteasr.projects.studio_save import capture_manual_save
    snapshot = core.client.request('studio_snapshot')
    assert snapshot['studio_state'].get('locked_speakers') == expected
    assert page.project.studio_state.get('locked_speakers') == expected
    assert page.timeline.locked_speakers == set(expected or ())
    saved = capture_manual_save(page, page.project, core.client.revision)
    assert thaw_json(saved.studio_state).get('locked_speakers') == expected


def test_click_lock_edit_unlock_undo_redo(desk):
    core = bind(desk.project)
    stack = desk.undo_stack
    click(desk)
    check(desk, core, ['S00'])
    assert stack.count() == 1 and desk.saved == [{'S00'}]
    stack.push(SetCueFieldsCommand(desk.project, '0', {'text': 'blocked'}, 'edit'))
    assert stack.count() == 1
    assert core.client.request('get', id='cue:0')['text'] == 'text'
    click(desk)
    check(desk, core, [])
    stack.undo()
    check(desk, core, ['S00'])
    stack.undo()
    check(desk, core, None)
    stack.redo()
    check(desk, core, ['S00'])
    stack.redo()
    check(desk, core, [])
    stack.push(SetCueFieldsCommand(desk.project, '0', {'text': 'accepted'}, 'edit'))
    assert core.client.request('get', id='cue:0')['text'] == 'accepted'


def test_group_one_transaction_and_history_jump(desk):
    desk.project.studio_state['locked_speakers'] = ['S00', 'S01']
    desk.timeline.set_project(desk.project)
    core = bind(desk.project)
    before = core.head
    click(desk, 'group_header')
    check(desk, core, ['S00', 'S01', 'S02'])
    assert desk.undo_stack.count() == 1
    click(desk, 'group_header')
    check(desk, core, ['S00'])
    assert desk.undo_stack.checkout(before)
    check(desk, core, ['S00', 'S01'])


def test_refused_lock_does_not_publish_or_consume_redo(desk, monkeypatch):
    core = bind(desk.project)
    click(desk)
    desk.undo_stack.undo()
    history = (desk.undo_stack.count(), desk.undo_stack.index(), core.head, list(desk.saved))
    errors = []
    desk.timeline.edit_blocked.connect(errors.append)

    def refuse(*args):
        raise RuntimeError('lock proposal rejected')

    monkeypatch.setattr(core, 'commit', refuse)
    click(desk, 'group_header')
    check(desk, core, None)
    assert (desk.undo_stack.count(), desk.undo_stack.index(), core.head, desk.saved) == history
    assert errors == ['lock proposal rejected']
    desk.undo_stack.redo()
    check(desk, core, ['S00'])


def test_unbound_rust_page_cannot_fall_back_to_python(desk):
    errors = []
    desk.timeline.edit_blocked.connect(errors.append)
    click(desk)
    assert errors and not desk.saved
    assert 'locked_speakers' not in desk.project.studio_state
    assert not desk.timeline.locked_speakers


def test_legacy_still_saves_without_undo_step(desk, monkeypatch):
    monkeypatch.delenv('TWOBYTE_UNIFIED_STUDIO')
    click(desk)
    click(desk, 'group_header')
    assert desk.project.studio_state['locked_speakers'] == ['S00', 'S01', 'S02']
    assert desk.saved == [{'S00'}, {'S00', 'S01', 'S02'}]
    assert desk.undo_stack.count() == 0
