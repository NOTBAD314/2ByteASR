"""Product checkpoint -> task events -> committed Studio history, offline ASR fixture."""
import json
import time
from dataclasses import asdict
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from scripts.verify_document_matched import fixture
from tests.test_ready_shard_pipeline import Legacy, create, payload, result
from tests.test_studio_manual_save import _Page, drain
from twobyteasr.projects.document_read import read_cues
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject, save_project, load_project
from twobyteasr.projects.unified_document import attached, bind, release
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.service import RunOptions, PipelineEvent
from twobyteasr.recognition.task_journal import TaskJournal
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio.studio_media_flow import StudioMediaFlowMixin
from twobyteasr.timeline.studio_commands import split_cue_command


@pytest.fixture
def editor(tmp_path, monkeypatch):
    from twobyteasr.studio import native_intent
    app = QApplication.instance() or QApplication([])
    raw = fixture(str(tmp_path/'source.mp4'),1,3)
    raw['cues'] = []
    project = SubtitleProject.from_dict(raw)
    target = save_project(project, tmp_path/'live.2byteproj')
    page = _Page(project,target)
    page.timeline = SimpleNamespace(playhead_ms=0,clip_selection=lambda:None,locked_speakers=set())
    page.session.undo_stack = HistoryStack(page)
    page.recognition_chip_label = QLabel(page)
    page.set_recognition_lane_note = page.recognition_chip_label.setText
    page._recognition_running = True
    page._subtitle_task_current = lambda task:False
    monkeypatch.setattr(native_intent,'refresh',lambda *a,**kw:None)
    own_loaded_project(project)
    bind_studio_reader(project)
    core = bind(project)
    assert core is not None
    try:
        yield page,core
    finally:
        if getattr(page,'_live_edit_pump',None):
            page._live_edit_pump.close()
        drain(page)
        release(project)
        page.deleteLater()
        app.processEvents()


def test_real_shards_in_history(editor,tmp_path):
    from twobyteasr.recognition import service
    from twobyteasr.studio import live_edit
    page,core = editor
    snap = dict(live_edit=True,project_id=page.project.project_id,fingerprint='mix',duration_ms=100000)
    job = 'first'
    journal = TaskJournal(job).create([page.project.media.path],RunOptions(job_id=job))
    ctx = RuntimeContext(job_id=job,requested_language='ja',recognition_snapshot=snap)
    ctx.task_journal = journal
    legacy = Legacy()
    def process(self,index,version,primary,local):
        part = result(index,version,primary)
        part.cues[0].speaker = 'S00'
        return part
    with activate_runtime_context(ctx):
        pipe = create(tmp_path,ctx,legacy,process)
        ctx.long_pipeline = pipe
        try:
            live_edit.begin(page,job,snap)
            for i in (1,2,0):
                pipe.accept(dict(payload(i),request_total=3))
                for f in pipe.futures.values():
                    f.result(timeout=6)
                for kind,_,data in legacy.events:
                    if data.get('shard_id')!=f'r{i+1:03}':
                        continue
                    journal.event(kind,data)
                    ev = service._studio_event(ctx,kind,data,dict(job_id=job))
                    ev = PipelineEvent(**json.loads(json.dumps(asdict(ev))))
                    for _ in range(2):
                        StudioMediaFlowMixin._record_recognition_task_event(page,kind,dict(ev.payload,job_id=job))
                pump = page._live_edit_pump
                pump.step()
                rows = read_cues(page.project)
                print('step',i,core.head,[(c.start_ms,c.text) for c in rows])
                if i==1:
                    assert len(rows)==1
                    page.undo_stack.push(split_cue_command(page.project,rows[0].id,10500,'は','い'))
            assert [c.text for c in read_cues(page.project)]==['はい','は','い','はい']
            assert attached(page.project) is core
            page.undo_stack.undo()
            assert [c.text for c in read_cues(page.project)]==['は','い','はい']
            page.undo_stack.redo()
            page.save()
            drain(page)
            assert not page.errors and page.undo_stack.isClean()
            assert [c.text for c in load_project(page.session.project_path).cues]==['はい','は','い','はい']
        finally:
            pipe.close()

def _deliver(page, i, *, job='retry', version='v1', revision=1, text='保留我'):
    payload = dict(shard_id=f'r{i+1:03}',input_version=version,job_id=job,
        studio_shard=dict(index=i,total=3,revision=revision,source='mix',project=page.project.project_id,
                          rows=[[i*2000+100,i*2000+1600,text,'S00',i+1]]))
    StudioMediaFlowMixin._record_recognition_task_event(page,'ready_shard_completed',payload)


def test_reopen_cancel_and_lock(editor,tmp_path):
    from twobyteasr.studio import live_edit
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    page,core = editor
    snap = dict(live_edit=True,project_id=page.project.project_id,fingerprint='mix',duration_ms=100000,
                project_path=str(page.session.project_path))
    job = 'retry'
    journal = TaskJournal(job).create([page.project.media.path],RunOptions(job_id=job))
    live_edit.begin(page,job,snap)
    page.timeline.locked_speakers.add('S00')
    _deliver(page,1)
    pump = page._live_edit_pump
    pump.step()
    assert not read_cues(page.project) and pump.live.states[1]=='locked'
    page.timeline.locked_speakers.clear()
    pump.step()
    key = read_cues(page.project)[0].id
    page.undo_stack.push(SetCueFieldsCommand(page.project,key,dict(text='人工稿'),'修字'))
    _deliver(page,1,revision=2,version='v2',text='晚到覆蓋')
    pump.step()
    assert read_cues(page.project)[0].text=='人工稿'
    _deliver(page,2)
    live_edit.detach(page)
    _deliver(page,0)
    assert len(read_cues(page.project))==1
    page.save()
    drain(page)
    assert not page.errors
    receipt = json.loads((journal.directory/'studio-shards.json').read_text(encoding='utf8'))
    assert receipt['receipt']['consumed']==[1]
    restored = load_project(page.session.project_path)
    newer = _Page(restored,page.session.project_path)
    own_loaded_project(restored)
    bind_studio_reader(restored)
    newer.session.undo_stack = HistoryStack(newer)
    newer.timeline = SimpleNamespace(playhead_ms=0,clip_selection=lambda:None,locked_speakers=set())
    newer.set_recognition_lane_note = lambda text:None
    newer._subtitle_task_current = lambda task:False
    newer.project_path = page.session.project_path
    newer._recognition_show_status = lambda stage:None
    try:
        assert bind(restored)
        options = RunOptions(job_id=job,resume=True,recognition_snapshot_json=json.dumps(snap))
        context = live_edit.resume_context(newer,options)
        live_edit.begin(newer,job,context['snapshot'])
        for i in (1,2,0):
            _deliver(newer,i)
            newer._live_edit_pump.step()
        assert [c.text for c in read_cues(restored)]==['保留我','人工稿','保留我']
        newer.undo_stack.undo()
        _deliver(newer,0)
        newer._live_edit_pump.step()
        assert len(read_cues(restored))==2 and newer.undo_stack.canRedo()
        print('reopen',[(c.start_ms,c.text) for c in read_cues(restored)])
    finally:
        live_edit.detach(newer)
        release(restored)
        newer.deleteLater()


def test_io_failure_late_and_switch(editor,monkeypatch):
    from twobyteasr.studio import live_edit
    from twobyteasr.storage import atomic_files
    page,core = editor
    snap = dict(live_edit=True,project_id=page.project.project_id,fingerprint='mix',duration_ms=100000)
    TaskJournal('disk').create([page.project.media.path],RunOptions(job_id='disk'))
    live_edit.begin(page,'disk',snap)
    _deliver(page,0,job='late')
    assert not getattr(page,'_live_edit_pump',None)
    _deliver(page,1,job='disk')
    pump = page._live_edit_pump
    def fail(*args,**kwargs):
        raise OSError('synthetic disk full')
    with monkeypatch.context() as m:
        m.setattr(atomic_files,'write_text_atomic',fail)
        pump.step()
    assert not read_cues(page.project) and 'disk full' in pump.live.fault
    _deliver(page,1,job='disk',revision=2,version='new',text='復原')
    _deliver(page,1,job='disk',text='舊版')
    pump.step()
    assert read_cues(page.project)[0].text=='復原'
    _deliver(page,2,job="disk")
    page.session.generation+=1
    pump.step()
    assert not pump.live.session and len(read_cues(page.project))==1
    print('recovered after disk fault, stale generation refused')


def test_default_route(editor):
    from twobyteasr.studio import live_edit
    page,_ = editor
    live_edit.begin(page,'default',{})
    _deliver(page,1)
    assert not getattr(page,'_live_edit_pump',None)
    assert not read_cues(page.project)



def test_bad_receipt_and_pending_final(editor):
    from twobyteasr.studio import live_edit
    page,core = editor
    snap = dict(live_edit=True,project_id=page.project.project_id,fingerprint='mix',duration_ms=100000)
    job = 'bad_record'
    journal = TaskJournal(job).create([page.project.media.path],RunOptions(job_id=job))
    record = journal.directory/'studio-shards.json'
    record.write_text('{"receipt": {}, "digest":"torn"}',encoding='utf8')
    live_edit.begin(page,job,snap)
    _deliver(page,1,job=job)
    assert '记录损坏' in page._live_edit_task.problem and not read_cues(page.project)
    live_edit.detach(page)
    job = 'pending'
    TaskJournal(job).create([page.project.media.path],RunOptions(job_id=job))
    live_edit.begin(page,job,snap)
    page._update_recognition_elapsed = lambda **kwargs:None
    page._caption_draft = object()
    for i in (1,2,0):
        _deliver(page,i,job=job)
    assert live_edit.finish(page,snap)
    pump = page._live_edit_pump
    pump.step()
    assert not read_cues(page.project)
    page._caption_draft = None
    for count in (1,2,3):
        pump.step()
        assert len(read_cues(page.project))==count
    assert page._live_edit_task is None
    assert '3/3' in page.save_state.text()
    print('protected torn receipt and drained pending imports one per turn')


def test_nonsharded_falls_through(editor):
    from twobyteasr.studio import live_edit
    page,_ = editor
    snap = dict(live_edit=True,project_id=page.project.project_id,fingerprint='mix',duration_ms=100000)
    live_edit.begin(page,'plain',snap)
    assert not live_edit.finish(page,snap)
    assert not page._live_edit_task and not read_cues(page.project)

