import gzip
import json
import threading
from types import SimpleNamespace as NS

import pytest


def test_sidecar_is_lazy_save_as_is_portable_and_old_backup_intact(tmp_path):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
    from twobyteasr.projects.recognition_evidence_store import EvidenceDirectory
    p=SubtitleProject(media=StudioMedia("x.mp4",duration_ms=6000),cues=[StudioCue("a",0,1000,"原稿")],
        asr_evidence={"a":{"text":"甲"*70000}},generation_metadata={"speaker_recovery":{"blob":"乙"*70000}})
    (tmp_path/'backup').mkdir()
    path=save_project(p,tmp_path/'task.2byteproj',compact=True)
    assert path.stat().st_size<65536
    loaded=load_project(path)
    assert '_external_asr' in vars(loaded) and isinstance(loaded.generation_metadata,EvidenceDirectory)
    assert 'speaker_recovery' in loaded.generation_metadata.refs
    assert loaded.generation_metadata['speaker_recovery']['blob']=='乙'*70000
    assert loaded.asr_evidence['a']['text']=='甲'*70000
    second=save_project(loaded,tmp_path/'export'/'task.2byteproj',compact=True)
    assert load_project(second).asr_evidence==p.asr_evidence
    p.asr_evidence['a']['text']='丙'*70000
    save_project(p,path,compact=True)
    assert load_project(tmp_path/'backup'/'task.previous.2byteproj').asr_evidence['a']['text']=='甲'*70000
    inline=tmp_path/'old.2byteproj'
    inline.write_text(json.dumps(p.to_dict()),'utf8')
    assert load_project(inline).asr_evidence==p.asr_evidence


def test_merge_only_new_edges_respects_break_and_undo():
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.speaker_organization import speaker_edit_command
    from twobyteasr.projects.studio_project import StudioCue,StudioMedia,StudioSpeaker,SubtitleProject
    app=QApplication.instance() or QApplication([])
    p=SubtitleProject(media=StudioMedia('x',duration_ms=8000),speakers=[StudioSpeaker(k) for k in 'abc'],
        cues=[StudioCue(str(i),i*1000,i*1000+500,'字',k) for i,k in enumerate('aaabbac')])
    p.cues[4].transform['display_break']=True
    cmd=speaker_edit_command(p,['b'],target='a')
    cmd.redo()
    assert [c.end_ms for c in p.cues]==[500,1500,3000,3500,4500,5500,6500]
    assert p.cues[2].transform['display_handoff']['speech_evidence_changed'] is False
    cmd.undo()
    assert p.cues[2].end_ms==2500 and p.cues[3].speaker_id=='b'
    cmd.redo()
    assert p.cues[2].end_ms==3000


def test_overlapping_voice_and_uncertain_probe_do_not_merge():
    from twobyteasr.recognition import scoped_voiceprint as v
    labels=['R001_S00','R001_S01','RECOVERY_300_API_S00','RECOVERY_301_FIRERED']
    raw=[dict(start=i*10+j*4,end=i*10+j*4+3.8,speaker=k) for i,k in enumerate(labels[:2]) for j in range(2)]
    raw += [dict(start=.1,end=2.0,speaker=labels[2]),dict(start=30,end=32,speaker=labels[3])]
    samples=[dict(label=r['speaker'],start=r['start'],end=r['end'],part=0) for r in raw]
    emb={'0|'+k+suffix:([1.,0.] if k==labels[0] else [0.,1.]) for k in labels[:2] for suffix in ('#w','#0','#1')}
    emb['0|'+labels[2]+'#w']=[1.,0.]
    emb['0|'+labels[3]+'#w']=[.7,.7]
    assert not v.proposals(raw,samples,emb)['automatic_groups']


def test_ready_slices_wait_for_own_evidence_and_bind_cache(tmp_path):
    from tests.test_ready_shard_pipeline import create,Legacy,result
    from twobyteasr.recognition.streaming_recognition import recording_slices
    from twobyteasr.recognition.run_context import activate_runtime_context, RuntimeContext
    from twobyteasr.recognition.firered_api_review import ReviewPlan,sparse_result
    from time import perf_counter
    rows=[dict(start=a,end=a+1.,text=str(a),speaker='R001_S00') for a in [0.,800.]]
    assert recording_slices(rows)[0][1]['after'][0]['text']=='800.0'
    first=threading.Event();calls=[];times={}
    def process(self,i,version,primary,local):
        times[i]=perf_counter()
        calls.append(i)
        if i==0:first.set()
        return result(i,version,primary)
    with activate_runtime_context(RuntimeContext(requested_language='zh')) as ctx:
        for iteration in range(2):
            graph=create(tmp_path,ctx,Legacy(),process)
            graph.recording_mode=True
            try:
                graph.set_sparse_plan(ReviewPlan('gap_only','test',((799,803),)))
                graph.submit_recording(rows)
                assert first.wait(2)
                if not iteration:
                    ready=perf_counter()
                    assert 1 not in calls
                graph.finish_timeline(sparse_result({'results':[]},[]))
                cues,_=graph.collect()
                assert len(cues)==2 and cues[0].cue_id<cues[1].cue_id
            finally:graph.close()
    assert times[0]<=ready<=times[1] and calls==[0,1]


def test_lyrics_receipt_never_overwrites_edit_or_changes_other_cues():
    from twobyteasr.recognition.background_lyrics import adopt,SPEAKER_ID
    from twobyteasr.recognition.recognition_result import cue_identity
    from twobyteasr.projects.studio_project import StudioCue,StudioMedia,SubtitleProject
    p=SubtitleProject(media=StudioMedia('x'),cues=[StudioCue(str(i),i*1000,i*1000+800,'歌') for i in range(2)])
    proposed=cue_identity(p)
    p.cues[0].text='人工修改'
    assert adopt(p,dict(status='completed',lines=proposed))==1
    assert p.cues[0].text=='人工修改' and p.cues[0].speaker_id=='S00'
    assert p.cues[1].speaker_id==SPEAKER_ID and p.speakers[-1].hidden


def test_parallel_gap_merge_never_duplicates_initial_rows():
    from twobyteasr.recognition.speech_coverage import make_state,recover
    from tests.test_speech_coverage import row
    gate=threading.Barrier(2)
    def runner(start,end):
        gate.wait(2)
        return [row(start,end,'补')]
    runner.parallel_gaps=True
    original=[row(0,1,'一'),row(10,11,'二'),row(20,21,'三')]
    state=make_state([dict(start=0,end=21,detector='firered_vad',confidence=.98)],original,duration=21)
    for gap in state['gaps']:
        gap.update(status='pending',first_missing_stage='parsed_response')
    out=recover(state,original,runner,source='api',context_seconds=0)
    assert len(out)==5 and [r['text'] for r in out]==['一','补','二','补','三']
    assert state['recovery_cost']['request_count']==2

def test_short_turns_do_not_flush_remote_batches(monkeypatch):
    import subtitle_core
    from twobyteasr.subtitle_rules import grouping
    from twobyteasr.recognition.evidence_windows import EvidenceWindows
    rows=[NS(segment_id=i,text='嗯。' if i%3==1 else '这里有个长句',speaker=str(i%2),start=i*2.,end=i*2.+1)
          for i in range(150)]
    monkeypatch.setattr(grouping,'_clear_short_utterance',lambda turn,tokens:turn[0].text=='嗯。')
    packed=grouping._pack_grouping_turns(rows,True,'zh',EvidenceWindows([]),10,2000)
    remote=[part for _,part,local in packed if not local]
    assert len(remote)==10 and all(len(part)==10 for part in remote)
    assert [r.segment_id for p in remote for r in p]==[r.segment_id for r in rows if r.text!='嗯。']
    assert len([p for _,p,local in packed if local])==50

def test_term_resolver_one_library_walk_across_three_passes(monkeypatch):
    from twobyteasr.glossary.terminology import GlossarySnapshot,GlossaryLibrary,TermEntry,TermResolver
    from twobyteasr.recognition.content_scene import ContentScene
    import twobyteasr.recognition.content_scene as scenes
    from time import perf_counter
    terms=tuple(TermEntry(f'原词{i}',(f'别称{i}',)) for i in range(1500))
    lib=GlossaryLibrary('one','词库','1',terms)
    scene=ContentScene(domain='隔离场景',domain_ids=('two',),source='user_selected')
    visited=[]
    monkeypatch.setattr(scenes,'library_domain',lambda x:(visited.append(x.id) or ('one','其它')))
    resolver=TermResolver(GlossarySnapshot((lib,)))
    calls=[]
    scan=resolver._scan
    def counted(*a,**kw):
        calls.append(1)
        return scan(*a,**kw)
    monkeypatch.setattr(resolver,'_scan',counted)
    start=perf_counter()
    for _ in range(3):
        for i in range(4727):
            text=f'字幕第{i}句'
            assert resolver.resolve(text,scene=scene).text==text
    elapsed=perf_counter()-start
    assert visited==['one'] and len(calls)==4727
    print(f'term_resolution_4727_three_reads_seconds={elapsed:.4f}')

def test_diagnostic_votes_actually_overlap_and_preserve_text():
    from tests.test_correction_second_opinion_20261122 import SNAPSHOT,segment,edit,judge
    from twobyteasr.subtitle_rules.correction_verification import verify_rejected_edits
    original='就三废'
    rows=[segment(1,original,edit(original,'三废','三费'))]
    gate=threading.Barrier(4)
    base,calls=judge({'三费'})
    def ask(*a,**kw):
        gate.wait(2)
        return base.complete(*a,**kw)
    assert verify_rejected_edits(rows,SNAPSHOT,provider=NS(complete=ask))==1 and len(calls)==4
    assert rows[0].text==original


def test_cancelled_shard_wait_writes_no_complete_checkpoint(tmp_path):
    from tests.test_ready_shard_pipeline import create,Legacy
    from twobyteasr.recognition.run_context import activate_runtime_context,RuntimeContext
    from twobyteasr.recognition.service import CancellationToken,CancelledError
    token=CancellationToken()
    def process(*_):
        pytest.fail('cancelled before required evidence')
    with activate_runtime_context(RuntimeContext(requested_language='zh',cancellation_token=token)) as ctx:
        graph=create(tmp_path,ctx,Legacy(),process)
        graph.recording_mode=True
        graph.submit_recording([dict(start=0.,end=2.,text='甲',speaker='R001_S00')])
        token.cancel()
        try:
            with pytest.raises(CancelledError):graph.collect()
        finally:graph.close()
    assert not [p for p in graph.root.glob('r*.json') if not p.name.endswith('-input.json')]

def test_post_delivery_job_returns_before_classification_and_publishes_only_owned_rows(tmp_path,monkeypatch):
    from twobyteasr.recognition import background_lyrics as lyrics
    from twobyteasr.projects.studio_project import SubtitleProject,StudioMedia,StudioCue
    from twobyteasr.recognition.recognition_result import cue_identity
    from twobyteasr.providers import ai_providers
    from time import monotonic,sleep
    p=SubtitleProject(media=StudioMedia('x'),cues=[StudioCue('a',0,1000,'一句歌')])
    request='a'*32
    p.generation_metadata[lyrics.METADATA_KEY]=dict(request=request,status='pending')
    gate,ready=threading.Event(),threading.Event()
    def classify(*_a,**_kw):
        ready.set()
        assert gate.wait(2)
        return {0}
    monkeypatch.setattr(lyrics,'classify',classify)
    monkeypatch.setattr(ai_providers,'provider_for_stage',lambda *a,**kw:None)
    path=tmp_path/'project.2byteproj'
    path.write_bytes(b'unchanged')
    lyrics.schedule(path,p.project_id,request,cue_identity(p),NS(execution_settings=lambda:{}),None)
    assert ready.wait(1) and lyrics.published(p,path) is None
    gate.set()
    end=monotonic()+2
    receipt=None
    while not receipt and monotonic()<end:
        receipt=lyrics.published(p,path)
        sleep(.005)
    assert path.read_bytes()==b'unchanged' and receipt['status']=='completed'
    assert lyrics.adopt(p,receipt)==1


def test_lyrics_batch_failure_keeps_other_double_confirmed_lines(monkeypatch):
    from twobyteasr.recognition import background_lyrics as lyrics
    monkeypatch.setattr(lyrics,'BATCH',2)
    def ask(provider,snapshot,rows,cancel):
        ids={r[0] for r in rows}
        if ids=={2,3}:raise ConnectionError()
        return ids
    monkeypatch.setattr(lyrics,'_ask',ask)
    failed=[]
    assert lyrics.classify([(i,'歌') for i in range(6)],None,provider=None,failed_batches=failed)=={0,1,4,5}
    assert failed==[[2,3]]

def test_full_firered_shards_advance_before_final_gpu_receipt(tmp_path,monkeypatch):
    from tests.test_ready_shard_pipeline import create,Legacy,result
    from twobyteasr.recognition import asr_schema
    from twobyteasr.recognition.run_context import activate_runtime_context,RuntimeContext
    from time import perf_counter
    monkeypatch.setattr(asr_schema,'normalize_firered_worker_result',lambda payload,jobs:payload)
    monkeypatch.setattr(asr_schema,'flatten_segment_tokens',lambda payload:payload['tokens'] if 'tokens' in payload else
                        [t for row in payload['results'] for t in row['tokens']])
    base=perf_counter();clock={};ready=threading.Event()
    def process(self,i,version,primary,local):
        assert local.recording_tokens and local.recording_tokens[0]['text']==str(i)
        clock[f'cloud_{i}']=perf_counter()-base
        if i==0:ready.set()
        return result(i,version,primary)
    with activate_runtime_context(RuntimeContext(requested_language='zh')) as ctx:
        g=create(tmp_path,ctx,Legacy(),process)
        g.recording_mode=True
        try:
            tokens=[dict(text=str(i),start=t,end=t+.4) for i,t in enumerate((0.,800.))]
            g.set_timeline_plan([dict(segment_id=i,offset=t) for i,t in enumerate((0.,36.,800.))])
            g.submit_recording([dict(start=t,end=t+.5,speaker='R001_S00',text=str(t)) for t in (0.,800.)])
            g.add_timeline_rows([dict(segment_id=0,tokens=tokens[:1]),dict(segment_id=1,tokens=[])])
            assert ready.wait(2) and 'cloud_1' not in clock
            clock['full_evidence_complete']=perf_counter()-base
            g.finish_timeline(dict(tokens=tokens))
            assert len(g.collect()[0])==2
            assert clock['cloud_0']<=clock['full_evidence_complete']<=clock['cloud_1']
            print('mock_overlap_seconds',clock)
        finally:g.close()

def test_mai_native_prefix_starts_only_sealed_slices_before_last_upload(tmp_path):
    from tests.test_ready_shard_pipeline import create,Legacy,result
    from twobyteasr.recognition.run_context import RuntimeContext,activate_runtime_context
    from twobyteasr.recognition.firered_api_review import ReviewPlan
    ready=threading.Event()
    def process(self,i,version,primary,local):
        ready.set()
        return result(i,version,primary)
    with activate_runtime_context(RuntimeContext(requested_language='zh')) as ctx:
        graph=create(tmp_path,ctx,Legacy(),process)
        graph.recording_mode=True
        try:
            graph.set_sparse_plan(ReviewPlan('gap_only','fixture'))
            def native(i):
                return dict(request_index=i,request_total=5,rows=[dict(start=t,end=t+1,text=str(t),speaker='R001_S00')
                        for t in (i*300.,i*300.+5.)])
            graph.native_recording_ready(native(2))
            assert not graph.inputs
            for i in (0,1,3):
                graph.native_recording_ready(native(i))
            assert ready.wait(2) and set(graph.inputs)=={0}
            raw=[r for i in range(5) for r in native(i)['rows']]
            graph.submit_recording(raw)
            assert graph.recording_identity and len(graph.collect()[0])==2
        finally:graph.close()

def test_corrupt_evidence_refuses_overwrite_and_formal_save_keeps_sidecars(tmp_path):
    from twobyteasr.projects.studio_project import SubtitleProject,StudioMedia,StudioCue,save_project,save_project_revision,load_project
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    p=SubtitleProject(media=StudioMedia('clip',duration_ms=2000),cues=[StudioCue('a',0,900,'原文')],
                      asr_evidence={'a':{'text':'甲'*80000}},generation_metadata={'speech_coverage':{'old':'乙'*80000}})
    p.validate()
    revision=StudioRevisionStore(p).persistence
    path,_=save_project_revision(revision,tmp_path/'formal.2byteproj',compact=True)
    data=json.loads(path.read_bytes());fields=data['recognition_evidence_files']['fields']
    assert set(fields)=={'speech_coverage','asr_evidence'} and load_project(path).asr_evidence==p.asr_evidence
    before=path.read_bytes()
    side=tmp_path/fields['asr_evidence']['file']
    side.write_bytes(gzip.compress(b'{}'))
    with pytest.raises(ValueError):save_project(p,path,compact=True)
    assert path.read_bytes()==before

def test_history_compatibility_freezes_large_evidence_without_deepcopy(monkeypatch):
    from twobyteasr.studio import history_drawer_ui as history
    from twobyteasr.projects.studio_project import StudioMedia,SubtitleProject
    p=SubtitleProject(media=StudioMedia('x'),generation_metadata={'speaker_recovery':
        {'raw_segments':[{'text':'甲'*100000}],'roles':{'A':'unconfirmed'}}})
    block=p.generation_metadata['speaker_recovery']
    original=history.deepcopy
    def guard(value,*args):
        assert value is not block and value is not block['raw_segments']
        return original(value,*args)
    monkeypatch.setattr(history,'deepcopy',guard)
    before=history._capture(p)
    block['roles']['A']='main'
    after=history._capture(p)
    changes=history._diff(before,after)
    assert changes==[[['generation_metadata','speaker_recovery','roles','A'],['unconfirmed'],['main']]]


def test_completion_events_keep_terminology_applied_counters_without_matches():
    from twobyteasr.recognition.reporting import completion_events
    kept=list(completion_events([dict(event='terminology_applied',replacement_count=7,
        scanned_segment_count=2445,matched_segment_count=12,changed_segment_count=5,
        matches=[{'segment_id':1,'huge':'x'*10000}],changes=[{'segment_id':1}])]))
    assert len(kept)==1 and kept[0]['replacement_count']==7 and kept[0]['scanned_segment_count']==2445
    assert 'matches' not in kept[0] and 'changes' not in kept[0]


def test_voiceprint_overlap_tolerates_chunk_edge_jitter_within_200ms():
    from twobyteasr.recognition import scoped_voiceprint as v
    assert not v._overlapping([(0.0, 5.0)], [(4.85, 9.0)])
    assert v._overlapping([(0.0, 5.0)], [(4.70, 9.0)])


def test_group_subtitles_use_ai_completes_with_protected_turn_count_and_reuses_quality(monkeypatch):
    import subtitle_core as core
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.recognition.transcript_data import SpeechSegment
    from twobyteasr.subtitle_rules import grouping
    from twobyteasr.subtitle_rules.language_rules import language_scope

    calls = []
    orig_q = grouping.quality_for_segments

    def counted_q(*a, **kw):
        calls.append(len(a[0]))
        return orig_q(*a, **kw)

    monkeypatch.setattr(grouping, 'quality_for_segments', counted_q)
    monkeypatch.setattr(grouping, 'retry_quality_windows', lambda q, b, *a, **kw: b)
    monkeypatch.setattr(grouping, 'preserve_rejected_windows', lambda *a, **kw: (a[1], []), raising=False)
    monkeypatch.setattr(
        'twobyteasr.subtitle_rules.ai_boundary_policy.preserve_rejected_windows',
        lambda q, b, *a, **kw: (b, []),
    )

    class Provider:
        def complete(self, messages, **kw):
            body = json.loads(messages[1]['content'])
            return json.dumps({'boundaries': [body['total_length']]})

    monkeypatch.setattr(grouping, 'provider_for_stage', lambda *a, **kw: Provider())
    snapshot = resolve_provider_snapshot({'models': {'ai_service': 'custom', 'provider_profiles': {
        'custom': {'base_url': 'http://127.0.0.1:1/v1', 'model': 'offline'}}}})
    events = []
    segs = [SpeechSegment(1, 0.0, 3.0, '今天我们测试一下断句流程是否正常完成', 0.9, [], speaker='S01')]
    with language_scope('zh'), activate_runtime_context(RuntimeContext(task_language='zh', enable_domain_terms=False), legacy=core):
        monkeypatch.setattr(grouping, 'record_run_event', lambda ev, **kw: events.append((ev, kw)))
        res = grouping.group_subtitles(segs, use_ai=True, provider_snapshot=snapshot)
    assert len(res) >= 1
    completed = [kw for ev, kw in events if ev == 'cloud_batches_completed']
    assert len(completed) == 1 and completed[0]['protected_turn_count'] == 1
    assert len(calls) <= 2


def test_reconcile_recording_preserves_unaffected_shards(tmp_path):
    from tests.test_ready_shard_pipeline import Legacy, result
    from twobyteasr.recognition.firered_api_review import sparse_result
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.recognition.streaming_recognition import LongMediaPipeline

    rows = [
        dict(start=0.0, end=2.0, text='第一片', speaker='R001_S00'),
        dict(start=800.0, end=802.0, text='第二片A', speaker='R002_S00'),
        dict(start=803.0, end=805.0, text='第二片B', speaker='R002_S00'),
        dict(start=1600.0, end=1602.0, text='第三片', speaker='R003_S00'),
    ]
    calls = []
    started_zero = threading.Event()
    release_zero = threading.Event()

    def process(self, index, version, primary, local):
        calls.append((index, [r['text'] for r in primary]))
        if index == 0:
            started_zero.set()
            assert release_zero.wait(2)
        return result(index, version, primary)

    with activate_runtime_context(RuntimeContext(requested_language='zh')) as ctx:
        from types import MethodType
        graph = LongMediaPipeline(
            context=ctx, legacy=Legacy(), pipeline=None, media_path='m.mp4',
            cache_context={'cache_dir': str(tmp_path), 'identity': {'audio': 'fixed'}},
            audio=[], seconds=2400, fps=30, paths={}, text_plan=NS(group=False, polish=False),
            recording_mode=True,
        )
        graph._process = MethodType(process, graph)
        try:
            graph.set_vad([])
            graph.finish_timeline(sparse_result({'results': []}, []))
            graph.submit_recording(rows)
            assert started_zero.wait(2)
            accepted = [rows[0], rows[1], rows[2], dict(start=1600.0, end=1602.0, text='第三片更新', speaker='R003_S00')]
            graph.reconcile_recording(accepted)
            release_zero.set()
            cues, _ = graph.collect()
            assert [c.text for c in cues] == ['第一片', '第二片A', '第三片更新']
            assert sum(1 for idx, _ in calls if idx == 0) == 1
        finally:
            graph.close()


def test_recording_pipeline_runs_five_shards_without_four_slot_starvation(tmp_path):
    from tests.test_ready_shard_pipeline import Legacy, result
    from twobyteasr.recognition.firered_api_review import sparse_result
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.recognition.streaming_recognition import LongMediaPipeline
    from twobyteasr.system.task_resources import python_cpu_section
    from types import MethodType

    rows = [dict(start=i * 800.0, end=i * 800.0 + 2.0, text=f'片{i}', speaker='R001_S00') for i in range(5)]
    barrier = threading.Barrier(5)

    def process(self, index, version, primary, local):
        barrier.wait(3)
        with python_cpu_section():
            pass
        return result(index, version, primary)

    with activate_runtime_context(RuntimeContext(requested_language='zh')) as ctx:
        ctx.execution_budget = NS(shard_workers=4, ai_requests=16, memory={})
        graph = LongMediaPipeline(
            context=ctx, legacy=Legacy(), pipeline=None, media_path='m.mp4',
            cache_context={'cache_dir': str(tmp_path), 'identity': {'audio': 'five'}},
            audio=[], seconds=3600, fps=30, paths={}, text_plan=NS(group=False, polish=False),
            recording_mode=True,
        )
        graph._process = MethodType(process, graph)
        try:
            assert graph.active_shard_limit >= 5
            graph.set_vad([])
            graph.finish_timeline(sparse_result({'results': []}, []))
            graph.submit_recording(rows)
            cues, _ = graph.collect()
            assert len(cues) == 5
        finally:
            graph.close()


def test_mai_openrouter_ssl_error_retries_up_to_four_while_http500_stays_bounded(monkeypatch):
    import numpy as np
    import requests
    from twobyteasr.recognition import asr

    endpoint = dict(
        provider='openrouter_word',
        protocol='openrouter_verbose_json',
        model='microsoft/mai-transcribe-2.5',
        url='https://openrouter.ai/api/v1/chat/completions',
        api_key='test-key',
    )
    ssl_calls = []

    class SSLRequests:
        exceptions = requests.exceptions

        def post(self, *a, **kw):
            ssl_calls.append(1)
            if len(ssl_calls) < 3:
                raise requests.exceptions.SSLError('EOF occurred in violation of protocol')
            return NS(status_code=200, reason='OK', text='{}',
                      json=lambda: {'text': '测试成功', 'segments': [], 'words': []})

    monkeypatch.setattr(asr, '_ASR_API_THROTTLE', NS(acquire=lambda: None, report_success=lambda: None, report_429=lambda *a: None))
    monkeypatch.setattr(asr.time, 'sleep', lambda *_: None)
    res = asr.call_qwen_asr_api(np.zeros(1600, dtype=np.float32), '', endpoint=endpoint, requests_module=SSLRequests())
    assert len(ssl_calls) == 3 and res['text'] == '测试成功'

    http500_calls = []

    class Http500Requests:
        exceptions = requests.exceptions

        def post(self, *a, **kw):
            http500_calls.append(1)
            return NS(status_code=500, reason='Server Error', text='{}', json=lambda: {'message': 'err'})

    with pytest.raises(asr._MaiTransient):
        asr.call_qwen_asr_api(np.zeros(1600, dtype=np.float32), '', endpoint=endpoint, requests_module=Http500Requests())
    assert len(http500_calls) == 2


def test_validate_final_cues_accepts_mixed_chinese_latin_within_length_cost():
    import subtitle_core as core
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.recognition.transcript_data import SpeechSegment
    from twobyteasr.subtitle_rules.language_rules import language_scope
    from twobyteasr.subtitle_rules.output import validate_final_cues

    with language_scope('zh'), activate_runtime_context(RuntimeContext(task_language='zh'), legacy=core):
        mixed = [
            core.SubtitleCue(1, 0.0, 1.83, '远行 那这里我们就打一发buff', 'S00'),
            core.SubtitleCue(2, 2.0, 3.65, '没事 我们这个加的buff是特性', 'S00'),
            core.SubtitleCue(3, 4.0, 6.00, 'OKOK那我们正常翻倍到100啊', 'S00'),
        ]
        segs = [SpeechSegment(i + 1, c.start, c.end, c.text, 0.9, []) for i, c in enumerate(mixed)]
        assert len(validate_final_cues(mixed, segs, 7.0, validate_text=False)) == 3

        plain_over = [core.SubtitleCue(1, 0.0, 2.5, '好 那我们就打一个三号位粒子震荡吧', 'S00')]
        plain_segs = [SpeechSegment(1, 0.0, 2.5, plain_over[0].text, 0.9, [])]
        with pytest.raises(RuntimeError, match='最终字幕超过硬性长度上限'):
            validate_final_cues(plain_over, plain_segs, 4.0, validate_text=False)


def test_resolve_residual_overlimit_spans_splits_or_marks_review():
    import subtitle_core as core
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.recognition.transcript_data import SpeechSegment
    from twobyteasr.subtitle_rules.ai_boundary_policy import annotate, resolve_residual_overlimit_spans
    from twobyteasr.subtitle_rules.grouping_quality import BoundaryQuality, mixed_chinese_length_cost
    from twobyteasr.subtitle_rules.language_rules import language_scope
    from twobyteasr.subtitle_rules.output import validate_final_cues

    sentences = [
        '好 那我们就打一个三号位粒子震荡吧',
        '我看看 有没有特别需要先发的场合',
        '他看来他的夫人是没什么攻击技能的',
    ]
    with language_scope('zh'), activate_runtime_context(RuntimeContext(task_language='zh'), legacy=core):
        for s in sentences:
            q = BoundaryQuality(s)
            resolved, receipts = resolve_residual_overlimit_spans(q, [q.total])
            pieces = q.index.pieces(resolved)
            assert len(pieces) >= 2 and all(mixed_chinese_length_cost(p) <= q.max_chars for p in pieces)
            assert receipts and receipts[0]['origin'] == 'local_minimal_fallback'

        # Overlong span whose remaining internal edges are blocked for local fallback is marked unresolved with review receipt
        blocked_text = '很多的很多很多的非常多的太多了很多的'
        q_blocked = BoundaryQuality(blocked_text)
        resolved_blocked, receipts_blocked = resolve_residual_overlimit_spans(q_blocked, [q_blocked.total])
        assert resolved_blocked == [q_blocked.total]
        assert receipts_blocked and receipts_blocked[0]['origin'] == 'unresolved'
        assert receipts_blocked[0]['requires_review'] is True
        cue = core.SubtitleCue(1, 0.0, 3.0, blocked_text, 'S00')
        annotate([cue], [q_blocked.total], resolved_blocked, receipts_blocked)
        assert cue.grouping_origin == 'unresolved'
        assert cue.grouping_boundary_receipt.get('requires_review') is True
        segs = [SpeechSegment(1, 0.0, 3.0, cue.text, 0.9, [])]
        assert len(validate_final_cues([cue], segs, 4.0, validate_text=False)) == 1


def test_ready_shard_cache_preserves_grouping_origin_and_receipt(tmp_path):
    from tests.test_ready_shard_pipeline import Legacy, create, result
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context

    with activate_runtime_context(RuntimeContext(requested_language='zh')) as ctx:
        graph = create(tmp_path, ctx, Legacy(), lambda self, i, v, p, l: result(i, v, p))
        try:
            r = result(0, 'v1', [dict(start=0.0, end=2.0, text='一' * 16, speaker='S00')])
            r.cues[0].grouping_origin = 'unresolved'
            r.cues[0].grouping_boundary_receipt = {'origin': 'unresolved', 'requires_review': True}
            cache_file = tmp_path / 'shard.json'
            graph._save(cache_file, r)
            loaded = graph._load(cache_file, 'v1')
            assert loaded is not None
            assert loaded.cues[0].grouping_origin == 'unresolved'
            assert loaded.cues[0].grouping_boundary_receipt['requires_review'] is True
        finally:
            graph.close()


def test_gap_only_reconcile_runs_affected_shard_once_and_cancels_superseded_running_shard(tmp_path):
    from types import MethodType
    from tests.test_ready_shard_pipeline import Legacy, create, result
    from twobyteasr.recognition.firered_api_review import ReviewPlan, sparse_result
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context

    rows = [
        dict(start=0.0, end=2.0, text='第一片', speaker='R001_S00'),
        dict(start=800.0, end=802.0, text='第二片', speaker='R002_S00'),
    ]
    calls = []
    started_zero = threading.Event()
    release_zero = threading.Event()
    cancelled_inside_zero = []

    def process(self, i, version, primary, local):
        calls.append((i, [r['text'] for r in primary]))
        if i == 0 and len([c for c in calls if c[0] == 0]) == 1:
            started_zero.set()
            assert release_zero.wait(2)
            cancelled_inside_zero.append(local.cancellation_token.is_cancelled)
        res = result(i, version, primary)
        from types import SimpleNamespace
        from twobyteasr.recognition.streaming_recognition import STRIDE
        res.cues = [
            SimpleNamespace(
                cue_id=(i + 1) * STRIDE + idx + 1,
                start=row['start'],
                end=row['end'],
                text=row['text'],
                speaker=row.get('speaker', 'S00'),
            )
            for idx, row in enumerate(primary)
        ]
        res.translation = {}
        return res

    with activate_runtime_context(RuntimeContext(requested_language='zh')) as ctx:
        graph = create(tmp_path, ctx, Legacy(), process)
        graph.recording_mode = True
        try:
            graph.set_vad([])
            # sparse window overlaps shard 1 (800..802), leaving shard 0 gap-free
            graph.set_sparse_plan(ReviewPlan('gap_only', 'test', ((798.0, 804.0),)))
            graph.submit_recording(rows)
            assert started_zero.wait(2)
            # Reconcile inserts a gap row in shard 1 and modifies shard 0 while shard 0 v0 is still running
            accepted = [
                dict(start=0.0, end=2.0, text='第一片更新', speaker='R001_S00'),
                dict(start=800.0, end=802.0, text='第二片', speaker='R002_S00'),
                dict(start=802.5, end=803.5, text='补录缺口', speaker='R002_S00', source='firered-gap-fill'),
            ]
            graph.reconcile_recording(accepted)
            release_zero.set()
            graph.finish_timeline(sparse_result({'results': []}, []))
            cues, _ = graph.collect()
            assert cancelled_inside_zero == [True]
            shard1_calls = [c for c in calls if c[0] == 1]
            assert len(shard1_calls) == 1
            assert shard1_calls[0][1] == ['第二片', '补录缺口']
            assert [c.text for c in cues] == ['第一片更新', '第二片', '补录缺口']
        finally:
            graph.close()


def test_externalized_project_survives_prepare_bind_and_verify_result_reference(tmp_path):
    from twobyteasr.projects.project_open_preparation import prepare
    from twobyteasr.projects.recognition_evidence_store import EvidenceDirectory
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
    from twobyteasr.recognition.recognition_result import (
        media_identity_for_task, stamp_result, verify_result_reference, working_reference,
    )

    media_file = tmp_path / 'sample.wav'
    media_file.write_bytes(b'RIFF\x24\x00\x00\x00WAVEfmt ')
    media_id = media_identity_for_task(media_file)

    proj_path = tmp_path / 'task.2byteproj'
    cues = [StudioCue(str(i + 1), i * 1000, i * 1000 + 800, f'测试字幕{i}') for i in range(70)]
    p = SubtitleProject(
        media=StudioMedia(str(media_file), duration_ms=70000),
        cues=cues,
        asr_evidence={str(i + 1): {'text': '甲' * 1200} for i in range(70)},
        generation_metadata={'speaker_recovery': {'blob': '乙' * 80000}},
    )
    stamp_result(p, proj_path, job_id='1' * 32, media_identity=media_id)
    save_project(p, proj_path, compact=True)

    loaded = load_project(proj_path)
    assert isinstance(loaded.generation_metadata, EvidenceDirectory)
    ref = working_reference(dict(loaded.generation_metadata['recognition_result']))
    prepare(loaded)
    bind_studio_reader(loaded)
    assert isinstance(loaded.generation_metadata, EvidenceDirectory)
    assert 'recognition_result' in loaded.generation_metadata
    verified = verify_result_reference(ref, project=loaded, project_path=proj_path)
    assert len(verified.cues) == 70


def test_record_run_event_concurrent_under_session_lease_is_fast(tmp_path, monkeypatch):
    import time
    from concurrent.futures import ThreadPoolExecutor
    from twobyteasr import runtime_paths
    from twobyteasr.recognition import cache as rec_cache

    monkeypatch.setenv('TWOBYTEASR_TEST_ROOT', str(tmp_path))
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path))
    monkeypatch.setattr(runtime_paths, '_CACHED_PATHS', None, raising=False)
    monkeypatch.setattr(rec_cache, 'RUN_LOG_ROOT', str(tmp_path / 'logs'))

    log_path = rec_cache.begin_run_event_log()
    try:
        t0 = time.perf_counter()

        def worker(tid):
            for i in range(100):
                rec_cache.record_run_event('terminology_polish_final', worker=tid, index=i)

        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(worker, range(5)))
        elapsed = time.perf_counter() - t0
    finally:
        rec_cache.end_run_event_log()

    lines = [l for l in (tmp_path / 'logs' / log_path.split('\\')[-1].split('/')[-1]).read_text('utf-8').splitlines() if l.strip()]
    # 1 run_started + 500 worker events
    assert len(lines) == 501
    assert elapsed < 2.0


def test_dynamic_shard_batch_workers_scales_up_for_tail_shards(tmp_path):
    from tests.test_ready_shard_pipeline import Legacy, create, result
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context

    class PendingFuture:
        def __init__(self, is_done=False):
            self._done = is_done

        def done(self):
            return self._done

    with activate_runtime_context(RuntimeContext(requested_language='zh')) as ctx:
        graph = create(tmp_path, ctx, Legacy(), lambda self, i, v, p, l: result(i, v, p))
        graph.recording_mode = True
        graph.budget = NS(shard_workers=4, ai_requests=16, memory={})
        graph.active_shard_limit = 5
        graph.total = 5
        try:
            graph.futures = {i: PendingFuture(False) for i in range(5)}
            assert graph._dynamic_shard_batch_workers() <= 5
            graph.futures = {0: PendingFuture(True), 1: PendingFuture(False), 2: PendingFuture(True),
                             3: PendingFuture(True), 4: PendingFuture(True)}
            assert graph._dynamic_shard_batch_workers() == 8
        finally:
            graph.close()


def test_long_pipeline_voiceprint_prefetch_wiring(monkeypatch):
    from contextlib import ExitStack
    import numpy as np
    import moss_firered_pipeline as mfp
    from twobyteasr.recognition import scoped_voiceprint as sv

    rows = [
        NS(start=start, end=start+4, speaker=label, confidence=.95, words=[])
        for label, starts in [('R001_S00',(0.,6.)),('R002_S00',(10.05,800.))]
        for start in starts
    ]
    vectors = {'0|'+row.speaker+suffix:[1.,0.]
               for row in rows for suffix in ('#w','#0','#1')}
    monkeypatch.setattr(sv,'analyze_audio',lambda source,*a,**kw: sv.proposals(source,sv.sample_windows(source),vectors))

    events = []
    reviews = []
    legacy = NS(
        SCRIPT_DIR='.',
        record_run_event=lambda name, **kw: events.append((name, kw)),
        add_review_item=lambda *a, **kw: reviews.append((a, kw)),
    )
    ctx = NS(cancellation_token=None, speaker_recovery={})
    audio = np.zeros(16000, dtype=np.float32)
    paths = {'speaker_embedding': '.', 'main_python': 'python'}
    processing = {'preserve_detected_tracks': False}
    audited = []

    with ExitStack() as stack:
        fut = mfp.start_scoped_voiceprint_review(stack, rows, audio, legacy, ctx, paths)
        cues = [NS(**vars(row),cue_id=i+1,text='对白',
                   display_timing_receipt={'acoustic_ms':[round(row.start*1000),round(row.end*1000)]})
                for i,row in enumerate(rows)]
        cues[1].end += .5
        mfp.review_scoped_voiceprints(cues,audio,legacy,ctx,paths,processing,audited.append,
                                     future=fut,source_rows=rows)

    immediate = {'preserve_detected_tracks':False}
    mfp.review_scoped_voiceprints(cues,audio,legacy,ctx,paths,immediate,lambda name:None,source_rows=rows)
    assert processing['voiceprint_review'] == immediate['voiceprint_review']
    assert audited == ['voiceprint']
    assert processing['voiceprint_review']['automatic_groups'] == [['R001_S00', 'R002_S00']]
