"""Real Studio writer, controlled Qt shell. GUI tests cover the visible surface."""
from pathlib import Path
from types import SimpleNamespace
import os
import pytest
from PySide6.QtWidgets import QApplication, QWidget

from tests.test_native_projection import opened
from twobyteasr.projects.unified_document import bind,release
from twobyteasr.projects.studio_project import save_project_revision,load_project
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.document_read import read_cues
from twobyteasr.studio.history_drawer_ui import HistoryStack,_plain,journal
from twobyteasr.studio.timeline_selection import TimelineSelectionMixin
from twobyteasr.timeline.studio_selection import ClipSelection

@pytest.fixture
def shell(monkeypatch):
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('requires unified sandbox and release worker')
    app=QApplication.instance() or QApplication([])
    page=QWidget()
    page.project=opened(monkeypatch)
    page.timeline=SimpleNamespace(playhead_ms=2000,clip_selection=ClipSelection,
        refresh_media_graph=lambda:None,set_playhead=lambda pos:None,
        selected_segment_ids=set(),selected_audio_clip_ids=set(),selected_video_clip_id='',selected_segment_id='')
    page.timeline.drop_gone_clips=lambda project:TimelineSelectionMixin.drop_gone_clips(page.timeline,project)
    page._seek=lambda t:None
    page.save_state=SimpleNamespace(setText=lambda t:None)
    page.undo_stack=HistoryStack(page)
    core=bind(page.project)
    try:
        yield page,core
    finally:
        release(page.project)
        page.close()


def edge(page,c,lo=0,hi=2000):
    assert page.undo_stack.submit_native(c,dict(op='ripple',start=lo,end=hi),'Q')


def test_freeze_revision_does_not_follow_mutation_or_close(shell):
    page,c=shell
    first=c.freeze()
    assert first is c.freeze()
    edge(page,c)
    second=c.freeze()
    assert second.revision==first.revision+1
    page.undo_stack.undo()
    release(page.project)
    assert first.read()['cues'][0]['start_ms']==60000
    assert second.read()['cues'][0]['start_ms']==58000
    assert second.read()['video_tracks'][0]['clips'][0]['source_in_ms']==2000


@pytest.mark.parametrize('nonempty', [False, True])
def test_pre_evidence_anchor_only_accepts_empty_default(shell, nonempty):
    import hashlib, orjson, zlib
    from twobyteasr.projects.unified_document import ANCHOR
    page, core = shell
    edge(page, core)
    anchor = journal(page.project)[ANCHOR]
    original = orjson.loads(zlib.decompress(bytes.fromhex(anchor['data'])))
    assert original.pop('asr_evidence') == {}
    raw = orjson.dumps(original)
    anchor.update(size=len(raw), data=zlib.compress(raw).hex(), sha256=hashlib.sha256(raw).hexdigest())
    release(page.project)
    if nonempty:
        page.project.asr_evidence = {'unproven': True}
        # Never taken over in silence: the evidence no step describes stays, as a step of its own.
        core = bind(page.project)
        assert core.client.request('studio_snapshot')['asr_evidence'] == {'unproven': True}
        graph = journal(page.project)
        assert graph['head'] == core.head and [['asr_evidence'], [], [{'unproven': True}]] in graph['nodes'][core.head]['delta']
    else:
        assert bind(page.project).client.request('studio_snapshot')['asr_evidence'] == {}


def test_native_branches_remain_walkable_after_save(shell,tmp_path):
    page,c=shell
    edge(page,c)
    left=c.head
    page.undo_stack.undo()
    edge(page,c,0,500)
    right=c.head
    p=page.project
    path,_=save_project_revision(c.pin(vars(p)['_formal_owner'].pin(p)),tmp_path/'branches.2byteproj',compact=True)
    release(p)
    page.project=reloaded=load_project(path,apply_annotations=False)
    bind_studio_reader(reloaded)
    core=bind(reloaded)
    page.undo_stack=HistoryStack(page)
    assert core.head==right
    assert page.undo_stack.checkout(left)
    assert read_cues(reloaded)[0].start_ms==58000
    page.undo_stack.undo()
    assert core.head==right and read_cues(reloaded)[0].start_ms==59500
    page.undo_stack.redo()
    assert core.head==left and read_cues(reloaded)[0].start_ms==58000
    assert len(journal(reloaded)['nodes'])==2


def test_content_beside_the_history_opens_as_one_more_step(shell,tmp_path):
    page,c=shell
    edge(page,c)
    p=page.project
    path,_=save_project_revision(c.pin(vars(p)['_formal_owner'].pin(p)),tmp_path/'changed.2byteproj')
    data=path.read_bytes()
    assert b'Line 0' in data
    path.write_bytes(data.replace(b'Line 0',b'Line X'))
    changed=load_project(path,apply_annotations=False)
    bind_studio_reader(changed)
    core=bind(changed)
    graph=journal(changed)
    assert read_cues(changed)[0].text=='Line X'
    assert core.client.request('studio_snapshot')['cues'][0]['text']=='Line X'
    assert graph['head']==core.head and [['cues',0,'text'],['Line 0'],['Line X']] in graph['nodes'][core.head]['delta']
    core.pin(vars(changed)['_formal_owner'].pin(changed))
    page.project=changed
    page.undo_stack.clear()
    assert page.undo_stack.checkout(c.head)
    assert read_cues(changed)[0].text=='Line 0'
    assert page.undo_stack.checkout('root')
    assert (read_cues(changed)[0].text,read_cues(changed)[0].start_ms)==('Line 0',60000)


def test_history_that_does_not_replay_starts_anew(shell,tmp_path):
    import hashlib,orjson,zlib
    from twobyteasr.projects.unified_document import ANCHOR,OUT_OF_REACH
    page,c=shell
    edge(page,c)
    old=c.head
    anchor=journal(page.project)[ANCHOR]
    content=orjson.loads(zlib.decompress(bytes.fromhex(anchor['data'])))
    content['video_tracks'][0]['clips'].pop()
    raw=orjson.dumps(content)
    anchor.update(size=len(raw),data=zlib.compress(raw).hex(),sha256=hashlib.sha256(raw).hexdigest())
    release(page.project)
    page.undo_stack.clear()
    shown=_plain(page.project,'cues')
    core=bind(page.project)
    graph=journal(page.project)
    assert graph['head']==core.head==graph[ANCHOR]['head']==old and set(graph['nodes'])=={old}
    assert core.client.request('studio_snapshot')['cues']==shown
    core.pin(vars(page.project)['_formal_owner'].pin(page.project))
    with pytest.raises(RuntimeError,match=OUT_OF_REACH):
        page.undo_stack.checkout('root')
    assert _plain(page.project,'cues')==shown and core.head==old


def test_manual_input_merges_only_the_gui_cursor(shell,tmp_path):
    from twobyteasr.studio.native_text import submit
    from twobyteasr.studio.native_intent import NativeCursor
    from twobyteasr.projects.document_read import read_cue_by_id,read_value
    page,core=shell
    p=page.project
    stack=page.undo_stack
    controller=SimpleNamespace(page=page,session=page)
    for text in ('直接','直接改字'):
        assert submit(controller,read_cue_by_id(p,'c0'),text,'编辑字幕')
    assert stack.count()==1 and isinstance(stack.command(0),NativeCursor)
    assert read_cues(p)[0].text=='直接改字'
    assert read_value(p,'studio_state','manual_caption_text')['c0']=='直接改字'
    assert core.client.request('studio_status')['edges']==2
    stack.undo()
    assert read_cues(p)[0].text=='Line 0' and core.head=='root'
    stack.redo()
    assert read_cues(p)[0].text=='直接改字'
    path,_=save_project_revision(core.pin(vars(p)['_formal_owner'].pin(p)),tmp_path/'typed.2byteproj')
    loaded=load_project(path,apply_annotations=False)
    bind_studio_reader(loaded)
    try:
        restored=bind(loaded)
        assert restored.head==core.head
        assert restored.client.request('get',id='cue:c0')['text']=='直接改字'
    finally:
        release(loaded)


def test_native_text_then_distant_ripple_keeps_manual_entry(shell,tmp_path):
    from twobyteasr.studio.native_text import submit
    from twobyteasr.studio.native_intent import push
    from twobyteasr.projects.document_read import read_cue_by_id,read_value
    page,core=shell
    p=page.project
    assert submit(SimpleNamespace(page=page,session=page),read_cue_by_id(p,'c0'),'保留','edit')
    assert push(page,dict(op='ripple',start=0,end=2000),'Q')
    assert read_cue_by_id(p,'c0').text=='保留'
    assert read_value(p,'studio_state','manual_caption_text')['c0']=='保留'
    path,_=save_project_revision(core.pin(vars(p)['_formal_owner'].pin(p)),tmp_path/'mixed.2byteproj')
    loaded=load_project(path,apply_annotations=False)
    bind_studio_reader(loaded)
    try:
        restored=bind(loaded)
        assert restored.head==core.head
    finally:
        release(loaded)
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert read_cue_by_id(p,'c0').text=='Line 0'


def test_speaker_recovery_validates_source_evidence(monkeypatch,tmp_path):
    from tests.test_speaker_recovery import fixture_project, rebuild_selected_speakers
    from twobyteasr.timeline.studio_commands import RecoverSpeakersCommand
    from twobyteasr.projects.studio_save import capture_manual_save
    if not os.environ.get('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('worker missing')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO','1')
    app=QApplication.instance() or QApplication([])
    page=QWidget()
    project,state=fixture_project()
    page.project=project
    stack=page.undo_stack=HistoryStack(page)
    core=bind(project)
    try:
        original=core.client.request('studio_snapshot')['asr_evidence']
        result=rebuild_selected_speakers(project,state,{'S02':'main','S03':'main','S06':'game'})
        stack.push(RecoverSpeakersCommand(project,result))
        expected=core.client.request('studio_snapshot')['asr_evidence']
        assert expected!=original and expected==project.asr_evidence
        stack.undo()
        assert core.client.request('studio_snapshot')['asr_evidence']==original
        stack.redo()
        destination,_=save_project_revision(capture_manual_save(page,project,3),tmp_path/'recovery.2byteproj')
        copy=load_project(destination,apply_annotations=False)
        assert copy.asr_evidence==expected
        try:
            assert bind(copy).client.request('studio_snapshot')['asr_evidence']==expected
        finally:
            release(copy)
    finally:
        release(project)
        page.close()

