import os
import pytest
from pathlib import Path
from PySide6.QtWidgets import QWidget,QApplication
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.unified_document import bind,release
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


@pytest.fixture
def session(monkeypatch):
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('Use unified_sandbox with Rust worker')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO','1')
    app=QApplication.instance() or QApplication([])
    page=QWidget()
    p=page.project=SubtitleProject(StudioMedia('movie.mp4',duration_ms=3000,width=320,height=180),
                    cues=[StudioCue('a',100,900,'alpha'), StudioCue('b',1100,1700,'beta')])
    p.validate()
    page.undo_stack=HistoryStack(page)
    core=bind(p)
    try:
        yield page,p,core
    finally:
        release(p)
        page.close()


def test_command_commit_undo_and_save(session):
    from twobyteasr.projects.studio_save import capture_manual_save
    page,p,core=session
    s=page.undo_stack
    s.push(SetCueFieldsCommand(p,'a',{'text':'accepted'},'edit'))
    def text():
        return core.client.request('get',id='cue:a')['text']
    assert text()=='accepted'
    s.undo()
    assert text()=='alpha'
    s.redo()
    assert text()=='accepted'
    assert capture_manual_save(page,p,5).cues[0].text=='accepted'
    s.undo()
    s.push(SetCueFieldsCommand(p,'a',{'text':'other'},'branch'))
    assert text()=='other'
    assert core.client.request('studio_status')['edges']==2
    with pytest.raises(RuntimeError):
        core.client.request('studio_edit',revision=0,parent=core.head,target='bad',delta=[])
    p.cues[0].text='unaccepted'
    with pytest.raises(RuntimeError):
        capture_manual_save(page,p,6)


def test_bad_delta_atomic(session):
    _,p,c=session
    with pytest.raises(RuntimeError):
        c.commit(c.head,'bad',[[['cues',0,'text'],['alpha'],['a']], [['cues',1,'text'],['wrong'],['b']]])
    assert c.client.request('get',id='cue:a')['text']=='alpha'
    assert c.client.revision==0


def test_reject_does_not_clear_previous_edits(session,monkeypatch):
    page,p,c=session
    stack=page.undo_stack
    stack.push(SetCueFieldsCommand(p,'a',{'text':'saved? no'},'first'))
    accepted=c.head
    def reject(*args):
        raise RuntimeError('rejected')
    monkeypatch.setattr(c,'commit',reject)
    with pytest.raises(RuntimeError,match='rejected'):
        stack.push(SetCueFieldsCommand(p,'b',{'text':'other'},'bad'))
    assert stack.index()==1 and stack.count()==1 and not stack.isClean()
    assert p.cues[1].text=='beta' and c.head==accepted
    stack.undo()
    assert p.cues[0].text=='alpha' and c.client.request('get',id='cue:a')['text']=='alpha'


def test_unaccepted_effects_refuse_save_and_export(session):
    from twobyteasr.projects.studio_save import capture_manual_save
    from twobyteasr.projects.unified_document import verify_export
    page,p,c=session
    p.effects['unknown']={'gain':1}
    with pytest.raises(RuntimeError):
        capture_manual_save(page,p,2)
    with pytest.raises(RuntimeError):
        verify_export(p)


def test_media_source_must_match(session):
    from twobyteasr.projects.unified_document import verify_export
    page,p,c=session
    p.media.path='different.mp4'
    with pytest.raises(RuntimeError):
        verify_export(p)


def test_a_window_that_fails_after_the_acceptance_changes_nothing_more(session):
    """The writer has accepted: the step stays, on both sides, and the reason is said."""
    page,p,c=session
    from types import SimpleNamespace
    said=[]
    page.save_state=SimpleNamespace(setText=said.append)
    def fail():
        raise RuntimeError('late callback')
    page.undo_stack.push(SetCueFieldsCommand(p,'a',{'text':'dirty'},'edit',changed=fail))
    assert p.cues[0].text==c.client.request('get',id='cue:a')['text']=='dirty'
    assert page.undo_stack.index()==1 and said==['late callback']
    page.undo_stack.undo()
    assert p.cues[0].text==c.client.request('get',id='cue:a')['text']=='alpha'


def test_checkout_across_reopen(session):
    page,p,c=session
    page.undo_stack.push(SetCueFieldsCommand(p,'a',{'text':'after'},'edit'))
    saved=c.head
    release(p)
    page.undo_stack=HistoryStack(page)
    current=bind(p)
    assert current.head==saved and page.undo_stack.checkout('root')
    assert current.client.request('get',id='cue:a')['text']=='alpha'
    page.undo_stack.undo()
    assert current.client.request('get',id='cue:a')['text']=='after'
