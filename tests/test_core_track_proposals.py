from types import SimpleNamespace
import pytest
from tests.test_unified_native_lifecycle import shell
from twobyteasr.projects.save_ownership import access
from twobyteasr.projects.unified_document import verify_export,bind,release
from twobyteasr.projects.studio_project import load_project,save_project_revision
from twobyteasr.projects.studio_save import capture_manual_save


def lyrics(p,path):
    from twobyteasr.studio.studio_lyrics_alignment import _import_plan
    from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand
    req=SimpleNamespace(points=(4000,4800),lines=('a',),enhance_voice=False)
    word=dict(start_ms=30,end_ms=240,posterior=.9)
    return ImportSubtitlesCommand(p,_import_plan(p,req,[dict(word,text='a',words=[word])]))

def visible(p,path):
    from twobyteasr.timeline.studio_commands import SetSpeakersVisibilityCommand
    return SetSpeakersVisibilityCommand(p,['S00'])

def master(p,path):
    from twobyteasr.studio.live_audio_meter import ApplyLimitedMaster
    return ApplyLimitedMaster(p,path/'test.wav',100.)

def alignment(p,path):
    from twobyteasr.studio.studio_realign import RealignWordsCommand
    return RealignWordsCommand(p,{'c0':dict(text='Line 0',words=[dict(text='Line',start_ms=60000,end_ms=60200)])})

@pytest.mark.parametrize('factory',[lyrics,visible,master,alignment])
def test_track_proposals(shell,tmp_path,monkeypatch,factory):
    page,c=shell
    p=page.project
    with access(p):
        cmd=factory(p,tmp_path)
    before=c.client.request('studio_snapshot')
    monkeypatch.setattr(cmd,'redo',lambda:pytest.fail('unverified mutation'))
    page.undo_stack.push(cmd)
    after=c.client.request('studio_snapshot')
    assert after!=before
    verify_export(p)
    path,_=save_project_revision(capture_manual_save(page,p,1),tmp_path/'saved.2byteproj',compact=True)
    disk=load_project(path,apply_annotations=False)
    try:
        worker=bind(disk)
        assert worker.head==c.head
        worker.checkout('root')
        assert worker.client.request('studio_snapshot')['cues']==before['cues']
    finally:
        release(disk)
    page.undo_stack.undo()
    verify_export(p)
    assert c.client.request('studio_snapshot')==before
    page.undo_stack.redo()
    verify_export(p)
    assert c.client.request('studio_snapshot')==after
