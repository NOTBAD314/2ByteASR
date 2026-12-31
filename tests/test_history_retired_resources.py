"""A reused history stack owns the current project only, including for grouped edits."""
import os
import weakref

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_session import StudioSession
from twobyteasr.projects.unified_document import bind, release
from twobyteasr.studio.history_drawer_ui import HistoryStack, journal
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


class Page(QWidget):
    @property
    def project(self):
        return self.session.project


@pytest.fixture
def page():
    app = QApplication.instance() or QApplication([])
    widget = Page()
    widget.session = StudioSession()
    widget.undo_stack = widget.session.undo_stack = HistoryStack(widget)
    try:
        yield widget
    finally:
        if widget.project is not None:
            release(widget.project)
            widget.session.close('test')
        widget.deleteLater()
        app.processEvents()


def _open(page, text):
    project = SubtitleProject(StudioMedia('fixture.mp4', width=320, height=180, duration_ms=2000),
                              cues=[StudioCue('same', 20, 800, text), StudioCue('b', 900, 1600, 'second')])
    project.validate()
    page.session.project = project
    if os.getenv('TWOBYTE_UNIFIED_STUDIO') == '1':
        assert bind(project)
    return project


def _edit(page, text):
    page.undo_stack.push(SetCueFieldsCommand(page.project, 'same', {'text': text}, 'edit text'))


def test_closed_group_never_keeps_its_document_or_its_proposal(page):
    stack = page.undo_stack
    old = _open(page, 'original')
    stack.beginMacro('outside')
    stack.beginMacro('inside')
    _edit(page, 'edited')
    stack.endMacro()
    assert stack.macro_depth == 1
    stack.endMacro()
    assert old.cues[0].text == 'edited' and stack.count() == 1
    stack.undo()
    assert old.cues[0].text == 'original'
    stack.redo()
    assert old.cues[0].text == 'edited'
    saved = journal(old)
    head = saved['head']
    ref = weakref.ref(old)
    release(old)
    page.session.close('project_switch')
    assert not stack.count() and stack.bound is None
    assert journal(old)['head'] == head and saved['nodes'][head]['label'] == 'outside'
    assert not getattr(stack, 'macro', None)
    assert not getattr(stack, '_macro_records', None)
    QApplication.processEvents()
    del old
    assert ref() is None
    current = _open(page, 'next')
    _edit(page, 'current')
    stack.undo()
    assert current.cues[0].text == 'next'


def test_clearing_commands_releases_stack_copy_without_erasing_saved_graph(page):
    stack = page.undo_stack
    old = _open(page, 'original')
    _edit(page, 'edited')
    head = journal(old)['head']
    graph = stack.graph
    assert graph['head'] == head
    release(old)
    page.session.close('project_switch')
    assert journal(old)['head'] == head and head in journal(old)['nodes']
    assert getattr(stack, 'graph', None) is not graph
    assert getattr(stack, '_saved_delta', None) is None
    assert not stack.route and stack.bound is None and stack.count() == 0
    current = _open(page, 'new')
    _edit(page, 'new edit')
    assert head not in journal(current)['nodes']
    stack.undo()
    assert current.cues[0].text == 'new'


def test_empty_group_and_clear_do_not_disable_further_edits(page):
    stack = page.undo_stack
    p = _open(page, 'start')
    stack.beginMacro('empty')
    stack.endMacro()
    stack.clear()
    assert not getattr(stack, 'macro', None)
    assert not stack.recording and stack.macro_depth == 0
    _edit(page, 'end')
    stack.undo()
    assert p.cues[0].text == 'start'
