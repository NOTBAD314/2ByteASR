import json
import time
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QUndoStack
from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue
from twobyteasr.timeline.studio_commands import split_cue_command, SetCueFieldsCommand
from twobyteasr.studio.live_edit import LiveEdit, read_batch
from tests.test_ready_shard_pipeline import Legacy, RuntimeContext, activate_runtime_context, create, result, payload


from twobyteasr.recognition.streaming_recognition import _digest

SOURCE = _digest({'audio':'immutable-fixture'})


def page_for(project=None):
    return SimpleNamespace(project=project or SubtitleProject(StudioMedia('media.mp4', duration_ms=30000)),
                           undo_stack=QUndoStack(), timeline=SimpleNamespace(locked_speakers=set()))


def test_first_cut(tmp_path):
    app = QApplication.instance() or QApplication([])
    page = page_for()
    calls = []
    legacy = Legacy()
    ctx = RuntimeContext(job_id='job', requested_language='ja', subtitle_output='bilingual')

    def process(self, index, version, primary, local):
        calls.append(index)
        return result(index, version, primary)

    live = LiveEdit(page, 'job', SOURCE, [(0,10000),(10000,20000),(20000,30000)])
    with activate_runtime_context(ctx):
        pipe = create(tmp_path, ctx, legacy, process)
        try:
            for i in (1,2,0):
                pipe.accept(dict(payload(i), request_total=3))
                deadline = time.monotonic()+5
                while not any(k=='ready_shard_completed' and e['shard_id']==f'r{i+1:03}' for k,_,e in legacy.events):
                    assert time.monotonic()<deadline
                    time.sleep(.002)
                event = next(e for k,_,e in legacy.events if k=='ready_shard_completed' and e['shard_id']==f'r{i+1:03}')
                version = event['input_version']
                live.expect(i, version)
                batch = read_batch(pipe, live.ticket(i), 'ready_shard_completed', event)
                assert live.offer(batch)
                assert not live.offer(batch)
                assert live.tick(busy=True) is None
                assert live.tick() == 'inserted'
                if i==1:
                    assert calls==[1]
                    page.undo_stack.push(split_cue_command(page.project,page.project.cues[0].id,10500,'は','い'))
                print(i, live.status(i), [(c.start_ms,c.text) for c in page.project.cues])
            assert [c.text for c in page.project.cues]==['はい','は','い','はい']
        finally:
            pipe.close()

from twobyteasr.studio.live_edit import LiveEditPump, Batch
from twobyteasr.recognition.task_journal import TaskJournal, read_record
from twobyteasr.studio.studio_media_flow import StudioMediaFlowMixin
import pytest

RANGES = [(0,10000),(10000,20000),(20000,30000)]


def make(live, i=0, version='v1'):
    return Batch(live.expect(i,version), ((i*10000,i*10000+900,'機器','S00',1),))


def test_ownership_and_reopen(tmp_path):
    page = page_for()
    page.project.cues.append(StudioCue('mine',11000,12000,'親手輸入'))
    live = LiveEdit(page,'job','asset',RANGES)
    old = make(live)
    live.offer(old)
    live.cancel()
    assert live.tick() is None and not live.offer(old)
    live.resume()
    assert not live.offer(old)
    current = make(live)
    assert live.offer(current)
    page.timeline.locked_speakers.add('S00')
    assert live.tick() == 'locked' and not page.undo_stack.count()
    page.timeline.locked_speakers.clear()
    assert live.tick() == 'inserted'
    key = page.project.cues[0].id
    page.undo_stack.push(SetCueFieldsCommand(page.project,key,dict(text='我的校對'),'修字'))
    assert not live.offer(make(live,0,'v2'))
    assert live.offer(make(live,1))
    assert live.tick() == 'protected'
    assert [c.text for c in page.project.cues]==['我的校對','親手輸入']
    page.undo_stack.undo()
    assert live.offer(make(live,2))
    assert live.tick()=='redo' and page.undo_stack.canRedo()
    page.undo_stack.redo()
    assert live.tick()=='inserted'
    page.undo_stack.undo()
    assert not live.offer(make(live,2))
    saved = tmp_path/'handoff.json'
    saved.write_text(json.dumps([page.project.to_dict(),live.snapshot()]), encoding='utf8')
    doc, receipt = json.loads(saved.read_text(encoding='utf8'))
    page2 = page_for(SubtitleProject.from_dict(doc))
    restored = LiveEdit(page2,'job','asset',RANGES,receipt=receipt)
    assert all(not restored.offer(make(restored,i)) for i in range(3))
    assert [c.text for c in page2.project.cues]==['我的校對','親手輸入']
    with pytest.raises(ValueError):
        LiveEdit(page2,'job','different',RANGES,receipt=receipt)
    print('reopened after undo:',receipt['consumed'],[c.text for c in page2.project.cues])


def test_switch_versions_and_deleted_range():
    page = page_for()
    live = LiveEdit(page,'job','asset',RANGES)
    stale = make(live)
    assert live.offer(stale)
    new = make(live,version='v2')
    assert not live.offer(stale) and live.tick() is None
    assert live.offer(new)
    live.protect(200,500)
    assert live.tick() is None and not live.offer(new)
    assert live.offer(make(live,1))
    original = page.project
    page.project = page_for().project
    assert live.tick() is None
    assert not page.project.cues and not original.cues and not live.session


def test_queued_display_and_late_final():
    app = QApplication.instance() or QApplication([])
    page = page_for()
    notes, tips = [], ['原提示']
    page.set_recognition_lane_note = notes.append
    page.recognition_chip_label = SimpleNamespace(setToolTip=tips.append,toolTip=lambda:tips[-1])
    live = LiveEdit(page,'job','asset',RANGES)
    busy = [True]
    pump = LiveEditPump(live,lambda:busy[0])
    try:
        batch = make(live,1)
        t = live.expect(2,'v')
        for phase,pct in [('asr',90),('grouped',30),('polished',50),('proxy',80),('waveform',70),('proxy',1)]:
            pump.progress.emit(t,phase,pct)
        pump.received.emit(batch)
        app.processEvents()
        pump.step()
        assert not page.project.cues
        busy[0] = False
        pump.step()
        assert len(page.project.cues)==1
        assert '辨識 90% · 斷句 30% · 校對 50% · 代理 80% · 波形 70%' in tips[-1]
        print(notes[-1],tips[-1])
        page.undo_stack.push(split_cue_command(page.project,page.project.cues[0].id,10400,'機','器'))
        StudioMediaFlowMixin.apply_recognition_cue_delta(page,dict(source_path='media.mp4',state='final',
            cues=[dict(id=page.project.cues[0].id,start_ms=10000,end_ms=10900,text='晚到')]))
        assert [c.text for c in page.project.cues]==['機','器']
    finally:
        pump.close()
    assert tips[-1]=='原提示' and notes[-1] is None


def test_checkpoint_replay(tmp_path):
    calls = []
    def process(self,index,version,primary,local):
        calls.append(index)
        return result(index,version,primary)
    journal = TaskJournal('job',root=tmp_path).create([],StudioMedia('media.mp4'))
    journal.event('remote_task_accepted',dict(request_key='paid-1',remote_id='synthetic'))
    page = page_for()
    live = LiveEdit(page,'job',SOURCE,RANGES)
    for attempt in range(2):
        legacy = Legacy()
        with activate_runtime_context(RuntimeContext(job_id='job', requested_language='ja')) as ctx:
            pipe = create(tmp_path,ctx,legacy,process)
            try:
                pipe.accept(payload(0))
                for future in pipe.futures.values():
                    future.result(timeout=5)
                for kind,_,event in legacy.events:
                    if kind.startswith('ready_shard_'):
                        journal.event(kind,event)
                record = read_record(journal.path)
                ticket = live.bind_shard(record,0)
                kind = 'ready_shard_cache_hit' if attempt else 'ready_shard_completed'
                event = next(e for k,_,e in legacy.events if k==kind)
                batch = read_batch(pipe,ticket,kind,event)
                assert batch is not None
                if not attempt:
                    live.cancel()
                    live.resume()
                    assert not live.offer(batch)
                else:
                    assert live.offer(batch) and live.tick()=='inserted'
                    assert record['task']['submissions']['paid-1']['remote_id']=='synthetic'
                    path = pipe.root/f'r001-{ticket.version}.json'
                    row = json.loads(path.read_text(encoding='utf8'))
                    row['data']['cues'][0]['text']='tampered'
                    path.write_text(json.dumps(row),encoding='utf8')
                    assert read_batch(pipe,ticket,kind,event) is None
                print(kind,'processor calls',calls)
            finally:
                pipe.close()
    assert calls==[0]



def test_worker_to_queued_editor(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace

    app = QApplication.instance() or QApplication([])
    page = page_for()
    page.set_recognition_lane_note = lambda note: None
    live = LiveEdit(page,'job',SOURCE,RANGES)
    pump = LiveEditPump(live,lambda:False)
    journal = TaskJournal('job',root=tmp_path).create([],StudioMedia('media.mp4'))
    legacy = Legacy()
    def process(self,index,version,primary,local):
        return result(index,version,primary)
    try:
        with activate_runtime_context(RuntimeContext(job_id='job',requested_language='ja')) as ctx:
            pipe = create(tmp_path,ctx,legacy,process)
            try:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    for i in (1,2,0):
                        pipe.accept(dict(payload(i),request_total=3))
                        for future in pipe.futures.values():
                            future.result(timeout=5)
                        events = [(k,e) for k,_,e in legacy.events if e.get('shard_id')==f'r{i+1:03}']
                        for kind,event in events:
                            journal.event(kind,event)
                        ticket = live.bind_shard(read_record(journal.path),i)
                        for kind,event in events:
                            live.event(ticket,kind,event)
                        kind,event = next((k,e) for k,e in events if k=='ready_shard_completed')
                        assert read_batch(pipe,replace(ticket,source='foreign'),kind,event) is None
                        assert read_batch(pipe,replace(ticket,job='foreign'),kind,event) is None
                        pool.submit(pump.checkpoint,pipe,ticket,kind,event).result(timeout=5)
                        assert not live.pending
                        if i==0:
                            other = page_for().project
                            page.project = other
                        app.processEvents()
                        pump.step()
                        if i==1:
                            page.undo_stack.push(split_cue_command(page.project,page.project.cues[0].id,10500,'は','い'))
                        print('worker',i,'rows',[(c.start_ms,c.text) for c in live.project.cues])
                assert not other.cues and not live.session
                assert [c.text for c in live.project.cues]==['は','い','はい']
            finally:
                pipe.close()
    finally:
        pump.close()


def test_bad_ranges_and_failure_fence():
    page = page_for()
    live = LiveEdit(page,'job',SOURCE,RANGES)
    b = make(live)
    live.event(b.ticket,'long_pipeline_progress',dict(request_index=0,phase='grouped'))
    assert '斷句 待確認' in live.status(0)
    assert live.offer(b)
    live.event(b.ticket,'ready_shard_failed',dict(shard_id='r001',input_version='v1'))
    assert not live.offer(b) and not live.tick()
    assert live.offer(Batch(live.expect(0,'v2'),((9950,10100,'跨界','S00',1),)))
    assert live.tick()=='failed' and not page.project.cues
    assert live.offer(Batch(live.expect(1,'v1'),()))
    assert live.tick()=='silent' and not page.undo_stack.count()
    assert live.offer(make(live,2))
    page.project.media.path='replacement.mp4'
    assert not live.tick() and not page.project.cues
