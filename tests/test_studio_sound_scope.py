"""Playhead Q/W preserve independent sound. Explicit ripple edits sound too."""
from dataclasses import asdict
import os
from types import SimpleNamespace
import pytest
from PySide6.QtWidgets import QApplication, QWidget
from scripts.verify_document_matched import fixture
from twobyteasr.projects.save_ownership import bind_studio_reader,own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject,load_project,save_project_revision
from twobyteasr.projects.unified_document import bind,release
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio import native_intent
from twobyteasr.timeline.studio_selection import ClipSelection


@pytest.fixture
def desk(monkeypatch,tmp_path):
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('requires isolated release')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO','1')
    monkeypatch.setattr(native_intent,'refresh',lambda *a,**kw:None)
    app=QApplication.instance() or QApplication([])
    page=QWidget()
    data=fixture(tmp_path/'media.mp4',200,100)
    data['audio_tracks'].insert(0,dict(id='A2',name='music',clips=[
        dict(id='bed',asset_id='src',timeline_in_ms=0,timeline_out_ms=12000,source_in_ms=1000,source_out_ms=13000),
        dict(id='later',asset_id='src',timeline_in_ms=14000,timeline_out_ms=15000,source_in_ms=0,source_out_ms=1000)]))
    p=page.project=SubtitleProject.from_dict(data)
    own_loaded_project(p)
    bind_studio_reader(p)
    page.timeline=SimpleNamespace(playhead_ms=2000,clip_selection=ClipSelection,locked_speakers=set(),
        selected_segment_ids=set(),selected_segment_id='',selected_video_clip_id='',selected_audio_clip_ids=set())
    page.undo_stack=HistoryStack(page)
    core=bind(p)
    try:yield page,p,core
    finally:
        release(p)
        page.close()
        app.processEvents()


@pytest.mark.parametrize('action',['ripple_start','ripple_end','range','split','delete'])
def test_sound_scope_and_branch(desk,action,tmp_path):
    page,p,core=desk
    before=core.client.request('studio_snapshot')
    stack=page.undo_stack
    if action=='range':
        assert native_intent.ripple(page,[(2000,4000)])
    elif action=='delete':
        assert native_intent.delete(page,ClipSelection(video_ids={'v0'}))
    else:
        assert native_intent.playhead(page,action,2000)
    assert type(stack.command(0)).__name__=='NativeCursor'
    after=core.client.request('studio_snapshot')
    assert [asdict(t) for t in p.audio_tracks]==after['audio_tracks']
    assert after['audio_tracks'][0]['id']=='A2'
    if action=='range':
        assert [row['timeline_in_ms'] for row in after['audio_tracks'][0]['clips']]==[0,2000,12000]
    else:
        assert after['audio_tracks'][0]==before['audio_tracks'][0]
    stack.undo()
    assert core.client.request('studio_snapshot')==before
    assert [asdict(t) for t in p.audio_tracks]==before['audio_tracks']
    stack.redo()
    assert core.client.request('studio_snapshot')==after
    path,_=save_project_revision(core.pin(vars(p)['_formal_owner'].pin(p)),tmp_path/'mix.2byteproj',compact=True)
    restored=load_project(path,apply_annotations=False)
    bind_studio_reader(restored)
    try:
        worker=bind(restored)
        assert worker.client.request('studio_snapshot')['audio_tracks']==after['audio_tracks']
        worker.checkout('root')
        assert worker.client.request('studio_snapshot')['audio_tracks']==before['audio_tracks']
    finally:
        release(restored)


def test_cached_audio_window_keeps_music_across_playhead_cut(desk):
    page,p,core=desk
    def music():
        rows=core.client.request('range',kind='audio',start=14000,end=15000)
        assert any(row['id']=='later' and row['start']==14000 for row in rows)
        assert any(row['id']=='later' for row in core.client.request('playback',at=14500)['audio'])
        assert not any(row['id']=='later' for row in core.client.request('playback',at=12500)['audio'])
    music()
    assert native_intent.playhead(page,'ripple_start',2000)
    music()
    page.undo_stack.undo()
    music()
    page.undo_stack.redo()
    music()


def test_stationary_link_rejected(desk):
    page,p,core=desk
    with pytest.raises(RuntimeError):
        core._send('studio_native',parent=core.head,target='wrong',command=dict(op='ripple',start=0,end=2000,fixed_audio=['A1']))
    assert core.client.revision==0
