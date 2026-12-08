from types import SimpleNamespace as NS
from twobyteasr.recognition.transcript_data import SubtitleCue
from twobyteasr.recognition import mai_boundaries as bounds
from twobyteasr.recognition.scoped_voiceprint import segment_decisions
from twobyteasr.subtitle_rules.timing import pull_late_starts_to_vad_onsets,finish_display_handoffs


def test_word_anchor_and_speaker_handoff():
    a=SubtitleCue(1,1.3,2.,'主播',speaker='API_S00');a.start_timing_basis='provider_words'
    b=SubtitleCue(2,2.1,3.,'旁白',speaker='API_S02')
    c=SubtitleCue(3,3.3,4.,'停顿',speaker='API_S02')
    pull_late_starts_to_vad_onsets([a,b,c],[dict(start=1.,end=2.)])
    finish_display_handoffs([a,b,c])
    # 2026-12-07: gaps of 500 ms or less are held to the next start, also across speakers.
    assert (a.start,a.end,b.end,b.start,c.start)==(1.3,2.1,3.3,2.1,3.3)


def test_compressed_segment_expands_only_on_confirmed_speech(monkeypatch):
    from twobyteasr.recognition import asr
    a=SubtitleCue(48,1.,1.34,'要出实体周边一样',speaker='API_S00')
    b=SubtitleCue(49,3.,4.,'后句',speaker='API_S01')
    events=[];reviews=[]
    ctx=NS(task_language='zh',speaker_recovery={})
    api=NS(record_run_event=lambda *a,**kw:events.append(kw),add_review_item=lambda *a,**kw:reviews.append(kw))
    monkeypatch.setattr(asr,'resolve_qwen_aligner_local_source',lambda:'model')
    calls=[]
    def align(audio,jobs,**kw):
        calls.extend(jobs);return {}
    monkeypatch.setattr(asr,'run_qwen_aligner_worker',align)
    monkeypatch.setattr(asr,'aligner_tokens',lambda payload:[dict(alignment_job='48',text=a.text,start=1.,end=2.5,confidence=.92)])
    bounds.repair_compressed([a,b],object(),4.,api,ctx)
    assert calls[0]['window_end_ms']>2400 and a.end==2.5 and not reviews
    a.end=1.34;b.start=1.6
    bounds.repair_compressed([a,b],object(),4.,api,ctx)
    assert a.end==1.34 and reviews[-1]['priority']==3 and reviews[-1]['severity']=='warning'


def test_segment_votes_require_both_clean_centroids_and_margin():
    rows=[];vectors={}
    for label,vec in [('API_S00',[1,0]),('API_S02',[0,1])]:
        for i in range(3):
            key=label+str(i);rows.append(dict(id=key,label=label,kind='anchor'))
            vectors['0|'+key]=vec
    for key,vec in [('stray',[1,0]),('real',[0,1]),('unclear',[1,1])]:
        rows.append(dict(id=key,label='API_S02',kind='probe',start=22,end=23,source_end=23))
        vectors['0|'+key]=vec
    result=segment_decisions(rows,vectors)
    assert [(r['old'],r['new']) for r in result]==[('API_S02','API_S00')]


def test_segment_receipt_applies_to_exact_source_and_respects_track_lock():
    from moss_firered_pipeline import review_scoped_voiceprints
    legacy=NS(record_run_event=lambda *a,**kw:None)
    def run(locked):
        c=SubtitleCue(158,257.65,258.16,'怎么摸',speaker='API_S02')
        c.source_spans=[dict(speaker_id='API_S02',source_time=[257.634,258.154])]
        other=SubtitleCue(157,256.65,257.23,'另一位',speaker='API_S02')
        other.source_spans=[dict(speaker_id='API_S02',source_time=[256.65,257.23])]
        r=dict(old='API_S02',new='API_S00',start=257.634,end=258.154,score=.9,margin=.30)
        ctx=NS(speaker_recovery={})
        review_scoped_voiceprints([other,c],None,legacy,ctx,{},dict(preserve_detected_tracks=locked),
                                  lambda *a:None,future=NS(result=lambda:dict(segment_decisions=[r])))
        return other,c,ctx
    other,c,ctx=run(False)
    assert other.speaker=='API_S02' and c.speaker=='API_S00'
    assert ctx.speaker_recovery['segment_reassignments'][0]['old']=='API_S02'
    assert run(True)[1].speaker=='API_S02'


def test_segment_calibration_uses_aggregate_consistency_and_rejects_ties():
    import numpy as np
    rows=[]; vectors={}
    def add(label,key,v,kind='anchor'):
        rows.append(dict(id=key,label=label,kind=kind,start=30.,source_end=34. if kind=='anchor' else 31.))
        vectors['0|'+key]=v
    for j,label in enumerate(('API_S00','API_S02')):
        for i in range(4):
            v=np.zeros(12);v[j]=.72;v[2+4*j+i]=(1-.72**2)**.5
            add(label,f'{j}-{i}',v)
    for key,a,b in [('stray',.87,.1),('narrator',.10,.85),('ambiguous',.65,.63)]:
        v=np.zeros(12);v[:2]=a,b;v[-1]=(1-a*a-b*b)**.5
        add('API_S02',key,v,'probe')
    audit=[]
    assert len(segment_decisions(rows,vectors,audit))==1
    assert [s['result'] for s in audit]==['reassigned','original','ambiguous']


def test_segment_calibration_excludes_probe_from_own_centroid_and_vetoes_unknown_voice():
    import numpy as np
    rows=[];vectors={}
    for label,v in [('API_S00',[1.,0.]),('API_S02',[0.,1.])]:
        for i in range(3):
            key=label+str(i);rows.append(dict(id=key,label=label,kind='anchor',start=i,source_end=i+2))
            vectors['0|'+key]=v
    rows.append(dict(id='short',kind='probe',label='API_S03',start=12.,source_end=12.7))
    vectors['0|short']=[.99,.01]
    audit=[];assert not segment_decisions(rows,vectors,audit)
    assert not any(r['has_current_centroid'] for r in audit)
    assert audit[-1]['result']=='no_source_support'


def test_temporal_disagreement_vetoes_even_a_strong_full_turn():
    rows=[];vectors={}
    for label,v in [('API_S00',[1.,0.]),('API_S01',[0.,1.])]:
        for i in range(4):
            key=label+str(i);rows.append(dict(id=key,label=label,kind='anchor'))
            vectors['0|'+key]=v
    rows.append(dict(id='p',kind='probe',label='API_S01',start=20.,source_end=22.))
    vectors['0|p']=[.92,.22]
    for i,v in enumerate(([1.,0.],[0.,1.])):
        k='v'+str(i);rows.append(dict(id=k,kind='check',parent='p',label='API_S01'));vectors['0|'+k]=v
    audit=[]; assert not segment_decisions(rows,vectors,audit)
    assert audit[-1]['result']=='conflicting_windows'


def test_segments_keep_label_when_track_centroids_may_be_same_voice():
    rows=[];vectors={}
    for label,vec in [('API_S00',[1.,0.]),('API_S02',[.5,.866])]:
        for i in range(4):
            key=label+str(i);rows.append(dict(id=key,label=label,kind='anchor'));vectors['0|'+key]=vec
    rows.append(dict(id='p',label='API_S02',kind='probe',start=8.,source_end=9.))
    vectors['0|p']=[1.,0.]
    audit=[]
    assert not segment_decisions(rows,vectors,audit)
    assert audit[-1]['result']=='confusable_tracks'
