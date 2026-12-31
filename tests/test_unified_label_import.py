import os
from types import SimpleNamespace
import pytest
from PySide6.QtWidgets import QApplication,QWidget
from tests.test_listen_labels import make,answered
from twobyteasr.subtitle_rules import listen_labels
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.projects.unified_document import bind,release


def test_label_import_individual_transactions_one_undo(monkeypatch):
    if not os.environ.get('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('requires an isolated document worker')
    app=QApplication.instance() or QApplication([])
    source,answers=answered()
    data=listen_labels.payload(source,answers)
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO','1')
    page=QWidget()
    p,items=make()
    page.project=p
    stack=page.undo_stack=HistoryStack(page)
    def set_text(key,text,*,command_text,origin):
        stack.push(SetCueFieldsCommand(p,key,{'text':text},command_text,origin=origin))
        return True
    page.cue_controller=SimpleNamespace(set_text=set_text)
    core=bind(p)
    before=[r.text for r in p.cues]
    try:
        report=listen_labels.load(page,data,items)
        assert not report['refused'],report['refused']
        assert len(report['applied'])==4
        assert stack.count()==1 and core.client.revision==4
        result=core.head
        assert [r.text for r in p.cues]==[r.text for r in source.cues]
        stack.undo()
        assert [r.text for r in p.cues]==before and core.head=='root'
        stack.redo()
        assert core.head==result
        assert [r.text for r in p.cues]==[r.text for r in source.cues]
        assert listen_labels.load(page,data,items)['unchanged']==4 and stack.count()==1
    finally:
        release(p)
        page.close()
        app.processEvents()
