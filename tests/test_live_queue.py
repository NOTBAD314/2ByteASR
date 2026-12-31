from tests.live_shard_fixture import material, LocalRecognizer, Shards, options
from twobyteasr.recognition.recognition_input import capture_recognition_snapshot
from twobyteasr.recognition.service import run_media_queue
from twobyteasr.projects.studio_project import load_project
from dataclasses import replace


def test_product_queue(tmp_path):
    movie,path = material(tmp_path)
    snapshot = capture_recognition_snapshot(load_project(path),str(path))
    snapshot.update(merge_in_studio=True,live_edit=True)
    observed = []
    pipeline = Shards()
    outcome = run_media_queue([str(movie)],replace(options(snapshot),job_id='synthetic'),
                              event_sink=observed.append,_legacy=LocalRecognizer(tmp_path),_pipeline=pipeline)
    print([(ev.kind,ev.payload.get('studio_shard')) for ev in observed if 'shard' in ev.kind])
    assert outcome.successes, outcome.results
    assert pipeline.calls==[1,2,0]
    ready = [ev.payload['studio_shard'] for ev in observed if ev.kind=='ready_shard_completed']
    assert [r['index'] for r in ready]==[1,2,0]
    assert all(r['source']==snapshot['fingerprint'] and r['rows'] for r in ready)
    assert [c.text for c in load_project(outcome.results[0].project_path).cues]==['第一段','中段剪輯','第三段']


def test_cancel_resume_reuses_producer_checkpoint(tmp_path):
    from twobyteasr.recognition.service import CancellationToken
    from twobyteasr.recognition.task_journal import TaskJournal, read_record, resume_options
    movie,path = material(tmp_path)
    snap = capture_recognition_snapshot(load_project(path),str(path))
    snap.update(merge_in_studio=True,live_edit=True)
    token = CancellationToken()
    def cancel_on_first(i):
        assert i==1
        token.cancel()
        token.raise_if_cancelled()
    first = Shards(cancel_on_first)
    events = []
    stopped = run_media_queue([str(movie)],replace(options(snap),job_id='resume_shards'),
                              event_sink=events.append,cancel_token=token,
                              _legacy=LocalRecognizer(tmp_path),_pipeline=first)
    assert first.calls==[1] and stopped.results[0].status=='cancelled'
    path = TaskJournal('resume_shards').path
    record = read_record(path)
    assert record['status']=='cancelled'
    assert record['task']['shards']['r002']['status']=='completed'
    saved,inputs = resume_options(path,{})
    second = Shards()
    events.clear()
    finished = run_media_queue(inputs,saved,event_sink=events.append,
                               _legacy=LocalRecognizer(tmp_path),_pipeline=second)
    print('processing',first.calls,second.calls,'events',[ev.kind for ev in events if 'shard' in ev.kind])
    assert finished.successes,finished.results
    assert second.calls==[2,0]
    hits = [event for event in events if event.kind=='ready_shard_cache_hit']
    assert len(hits)==1 and hits[0].payload['studio_shard']['rows'][0][2]=='中段剪輯'
    assert len(read_record(path)['task']['attempts'])==2

    restored = read_record(path)['task']['shards']['r002']
    print('disk after resume',restored)
    assert restored['status']=='completed' and restored['cue_count']==1


def test_cache_hit_precedes_queued_event(tmp_path):
    from twobyteasr.recognition.task_journal import TaskJournal, read_record
    from twobyteasr.recognition.service import RunOptions
    journal = TaskJournal('orders').create([],RunOptions(job_id='orders'))
    payload = dict(shard_id='r001',input_version='current')
    journal.event('ready_shard_cache_hit',dict(payload,cues=7))
    journal.event('ready_shard_queued',payload)
    assert read_record(journal.path)['task']['shards']['r001']['cue_count']==7
    journal.event('ready_shard_queued',dict(payload,input_version='other'))
    assert read_record(journal.path)['task']['shards']['r001']['status']=='queued'

