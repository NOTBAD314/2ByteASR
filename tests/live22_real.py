"""Offline 26 minute Paraformer acceptance. No mocked recognizer, tokens or shard processor."""
import hashlib,json,os,time,wave
from pathlib import Path


def source():
    import numpy as np
    path=Path(os.environ['TWOBYTE_UNIFIED_HOME']).parents[2]/'speech.wav'
    with wave.open(str(path)) as f:
        assert (f.getnchannels(),f.getframerate(),f.getsampwidth())==(1,16000,2)
        raw=np.frombuffer(f.readframes(f.getnframes()),dtype='<i2')
    assert len(raw)>16000*600
    return np.resize(raw,1560*16000).astype('float32')/32768.


def recognize(home, snapshot, sink, *, stop_after=0, resume=False):
    import subtitle_core as legacy
    import moss_firered_pipeline as pipeline
    from twobyteasr.recognition import asr,cache,local_live,service,vad
    from twobyteasr.recognition.run_context import RuntimeContext,activate_runtime_context
    from twobyteasr.recognition.streaming_recognition import LongMediaPipeline
    from twobyteasr.recognition.task_journal import TaskJournal
    from twobyteasr.recognition.text_ai_plan import TextAIPlan
    import platform,sys
    if snapshot.get('audio_graph'):
        from twobyteasr.recognition.recognition_input import prepare_recognition_input
        import numpy as np
        assert len(snapshot['audio_graph']['segments'])>=2
        snapshot.setdefault('request_fingerprint',snapshot['fingerprint'])
        prepared=prepare_recognition_input(snapshot,home/'mix',os.environ['TWOBYTEASR_FFMPEG'])
        with wave.open(str(prepared),'rb') as f:
            assert f.getframerate()==16000 and f.getnchannels()==1
            audio=np.frombuffer(f.readframes(f.getnframes()),dtype='<i2').astype('float32')/32768.
        assert len(audio)==1560*16000
    else:
        audio=source()
    identity=hashlib.sha256(audio.tobytes()).hexdigest()
    opts=service.RunOptions(job_id='local26',recognition_language='zh',recognition_snapshot_json=json.dumps(snapshot))
    journal=TaskJournal(opts.job_id).create([snapshot['project']['media']['path']],opts)
    journal.acquire(resume=resume)
    ctx=RuntimeContext(requested_language='zh',job_id=opts.job_id,recognition_snapshot=snapshot)
    ctx.task_language='zh'
    ctx.task_journal=journal
    ctx.identity_task_active=True
    ctx.asr_settings_snapshot={'switches':{'enable_ai_polish':False,'use_ai_grouping':False},'models':{'primary_asr_backend':'paraformer','firered_asr_backend':'off','qwen_asr_backend':'off'}}
    ctx.media_identity={'fingerprint':identity}
    legacy.PRIMARY_ASR_BACKEND='paraformer'
    legacy.FIRERED_ASR_BACKEND=legacy.QWEN_ASR_BACKEND='off'
    legacy.RUNTIME_SETTINGS=ctx.asr_settings_snapshot
    active=[]
    def forward(kind,data):
        if kind in ('local_primary_window','ready_shard_completed','ready_shard_cache_hit','ready_shard_failed','ready_shard_queued','long_pipeline_progress'):
            event=service._studio_event(ctx,kind,data,{'job_id':ctx.job_id})
            if kind in ('ready_shard_completed','ready_shard_cache_hit'):
                active.append(event)
            sink(event)
    print('AUDIO',len(audio),identity,flush=True)
    assert local_live.admitted(ctx,legacy,1560)
    with activate_runtime_context(ctx,legacy=legacy),cache.run_event_observer(forward):
        asr.begin_local_asr_session()
        if snapshot.get('audio_graph'):
            from twobyteasr.projects.studio_project import load_project
            ctx.studio_project_path=str(home/'recognized.2byteproj')
            legacy.RUNTIME_STUDIO_PROJECT_PATH=ctx.studio_project_path
            try:
                pipeline.process_media(str(prepared),1,1,legacy,runtime_context=ctx)
                saved=load_project(ctx.studio_project_path)
                print('DELIVERED',len(saved.cues),len(active),flush=True)
                assert len(active)>40 and saved.cues
                journal.finish(status='completed')
                from types import SimpleNamespace
                return [SimpleNamespace(start=c.start_ms/1000,end=c.end_ms/1000,text=c.text) for c in saved.cues]
            finally:
                journal.close()
                asr.end_local_asr_session(force=True)
        graph=LongMediaPipeline(context=ctx,legacy=legacy,pipeline=pipeline,media_path=snapshot['project']['media']['path'],
            cache_context={'cache_dir':str(home/'cache'),'identity':{'audio':identity}},audio=audio,
            seconds=1560,fps=25,paths={},text_plan=TextAIPlan(polish=False,group=False))
        ctx.long_pipeline=graph
        ctx.primary_ready_callback=graph.accept
        try:
            regions=pipeline.detect_lightweight_vad(audio,legacy)
            graph.set_vad(vad.VadRegions(regions,execution=vad.receipt('lightweight_vad','lightweight_vad',1560)))
            print('VAD',len(regions),flush=True)
            rows=local_live.transcribe(graph)
            cues,_=graph.collect()
            print('RESULT',len(cues),len(active),graph.total,flush=True)
            assert len(active)==graph.total and cues and rows
            assert all('rows' in e.payload['studio_shard'] for e in active)
            journal.finish(status='completed')
            return cues
        finally:
            graph.close()
            journal.close()
            asr.end_local_asr_session(force=True)

