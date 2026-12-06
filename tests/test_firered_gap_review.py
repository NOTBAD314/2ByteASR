import json
from types import SimpleNamespace as NS
import numpy as np
from twobyteasr.recognition.firered_api_review import plan_review,prepare_sparse,sparse_result,trusted_vad
from twobyteasr.recognition.vad import VadRegions
from twobyteasr.storage.settings import DEFAULT_SETTINGS,save_runtime_settings,load_runtime_settings

cfg={'switches':{'firered_full_pass_for_api':False}}

def vad(end,spans):
    return VadRegions([dict(start=a,end=b,detector='firered_vad') for a,b in spans],
        execution=dict(actual_backend='firered_vad',status='complete',start=0.,end=end))

def row(a,b):
    return dict(start=a,end=b,text='有',timing_precision='word',tokens=[dict(start=a,end=b,text='有')])

def test_old_settings_and_task_snapshot(tmp_path):
    from twobyteasr.recognition.service import RunOptions
    assert DEFAULT_SETTINGS['switches']['firered_full_pass_for_api'] is False
    save_runtime_settings({'switches':{}},tmp_path)
    assert load_runtime_settings(tmp_path)[0]['switches']['firered_full_pass_for_api'] is False
    data=save_runtime_settings(cfg,tmp_path)[0]
    frozen=RunOptions.from_legacy(NS(RUNTIME_SETTINGS=data))
    data['switches']['firered_full_pass_for_api']=True
    assert json.loads(frozen.settings_snapshot_json)['switches']['firered_full_pass_for_api'] is False
    assert load_runtime_settings(tmp_path)[0]['switches']['firered_full_pass_for_api'] is False

def test_full_fallback_and_no_gap_are_distinct():
    speech=vad(10,[(0,8)])
    for settings,primary,backend,rows,regions in (({'switches':{'firered_full_pass_for_api':True}},'api','local',[row(0,8)],speech),
            (cfg,'moss','local',[row(0,8)],speech),(cfg,'api','off',[row(0,8)],speech),
            (cfg,'api','local',[{'start':0,'end':8,'text':'未有词时钟'}],speech),
            (cfg,'api','local',[row(0,8)],list(speech))):
        assert plan_review(settings,primary,backend,rows,regions,10).mode=='full'
    plan=plan_review({},'api','local',[row(0,8)],speech,10)
    assert plan.mode=='gap_only' and not plan.windows
    assert sparse_result({'results':[]},[])['segments']==[]
    assert not trusted_vad(speech,100)

def test_padded_packs_map_only_measured_gap_tokens(tmp_path):
    speech=vad(60,[(0,4),(8,11),(41,44)])
    plan=plan_review(cfg,'api','local',[row(0,4)],speech,60)
    jobs=prepare_sparse(np.zeros(60*16000,dtype='<f4'),plan,tmp_path)
    assert len(jobs)==1
    a,b=jobs[0]['piece_map']
    second=(b['packed_sample']/16000)
    row0=dict(segment_id=1,text='原前后',confidence=.8,alignment_status='aligned',
        transcription_status='success',timestamp_geometry='validated',timestamp_source='ctc_forced_alignment',
        timestamp_reliability='measured',evidence_version='test',timestamp=[
          dict(text='原',start=.05,end=.15),dict(text='前',start=1,end=1.3),
          dict(text='串接',start=second-.15,end=second+.2),dict(text='后',start=second+1,end=second+1.3)])
    result=sparse_result({'results':[row0]},jobs)
    assert [r['text'] for r in result['segments']]==['前','后']
    assert np.allclose([r['start'] for r in result['segments']],[8.4,41.4])
    assert result['metadata']['context_tokens_excluded']==2
    assert not sparse_result({'results':[dict(row0,timestamp_reliability='estimated')]},jobs)['segments']


def test_full_review_skips_silence_without_discarding_vad_negative_audible_audio():
    from twobyteasr.recognition.firered_api_review import silent_window
    assert silent_window(np.zeros(64),True,False)
    assert silent_window(np.full(64,.00004),False,True)
    assert not silent_window(np.full(64,.00004),True,True)
    assert not silent_window(np.full(64,.1),False,True)


def test_worker_heartbeat_reports_steps_without_inventing_completed_windows():
    from twobyteasr.app.recognition_status_text import recognition_event_text
    from twobyteasr.app.ui import MainWindow
    data=dict(backend='firered',worker_state='batch_heartbeat',phase='decoding',decode_steps=144,
              completed_chunks=0,total_chunks=397)
    assert '144' in recognition_event_text('asr_worker_progress',data)
    assert MainWindow._live_fraction('asr_worker_progress',data)==0
    assert MainWindow._is_fresh_output('asr_worker_progress',data,dict(data,decode_steps=128))
    assert not MainWindow._is_fresh_output('asr_worker_progress',data,dict(data,elapsed_ms=20))


def test_settings_save_and_reopen_offscreen(tmp_path):
    from pathlib import Path
    import os,sys,subprocess
    tool=Path(__file__).resolve().parents[1]/'scripts/verify_firered_review_settings.py'
    subprocess.run([sys.executable,'-B',str(tool),str(tmp_path/'ui')],env={**os.environ,'QT_QPA_PLATFORM':'offscreen'},
                   check=True,timeout=30)
    rows=json.loads((tmp_path/'ui/result.json').read_bytes())
    assert [r['after'] for r in rows]==[True,False,True]
    assert len(set(r['label'] for r in rows))==3
