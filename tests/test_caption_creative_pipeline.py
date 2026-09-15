import copy,json
from pathlib import Path
from types import SimpleNamespace
import pytest
from twobyteasr.caption_creative_pipeline import (ThemeLedger,digest,canonical,accept_authored_set,
    reviewed_concepts,request_creative_options,validate_material_contract,resume_authored)
from scripts.author_balatro_candidates import candidates

def authored(tmp_path):
    ledger=ThemeLedger(tmp_path,'Balatro 三个不同构图')
    result=accept_authored_set({'candidates':candidates()},ledger,'test','test')
    return ledger,result

def review(ledger):
    paths=[]
    for index in range(5):
        path=ledger.root/f'frame-{index}.png';path.write_bytes(b'actual-test-fixture'+bytes([index]));paths.append(path)
    for ident in 'ABC':ledger.record_preview(ident,paths,dict(pixels_inspected=True,scores=dict(theme=8,color=8,material=8,composition=8,typography=8),reviewer='test fixture'))
    return paths

def test_authored_dom_survives_and_three_different_structures(tmp_path):
    ledger,result=authored(tmp_path)
    assert len(result.concepts)==3
    assert [c['composition'] for c in result.concepts]==[c['composition_family'] for c in candidates()]
    assert len({c['generated_source_hash'] for c in ledger.value['candidates']})==3
    assert all(s['raw_prompt_hash']==digest('Balatro 三个不同构图') and s['theme_preserved'] for s in ledger.value['stages'])
    assert 'pressed_ticket' not in canonical(ledger.value['candidates'])

def test_cache_key_covers_prompt_reference_bytes_and_version(tmp_path):
    ref=tmp_path/'reference.html';ref.write_text('one')
    one=ThemeLedger(tmp_path/'one','Balatro',references=[(ref,'positive')]).value['cache_key']
    assert ThemeLedger(tmp_path/'two','Crystal',references=[(ref,'positive')]).value['cache_key']!=one
    ref.write_text('two')
    assert ThemeLedger(tmp_path/'three','Balatro',references=[(ref,'positive')]).value['cache_key']!=one

@pytest.mark.parametrize('stage',['art_direction_contract','design_spec','generated_source'])
def test_lost_theme_or_actual_material_layer_stops_candidate(tmp_path,stage):
    rows=candidates()
    if stage=='generated_source':rows[0][stage]['cueHtml']=rows[0][stage]['cueHtml'].replace('foil-shimmer','absent-foil')
    else:rows[0][stage]['theme']='Crystal'
    with pytest.raises(ValueError):accept_authored_set({'candidates':rows},ThemeLedger(tmp_path,'Balatro'),'test','test')

def test_score_cannot_bypass_unseen_or_changed_pixels(tmp_path):
    ledger,result=authored(tmp_path)
    with pytest.raises(ValueError):reviewed_concepts(result.concepts)
    paths=review(ledger);assert reviewed_concepts(result.concepts,raw_user_prompt='Balatro 三个不同构图')
    paths[0].write_bytes(b'changed')
    with pytest.raises(ValueError,match='预览文件'):reviewed_concepts(result.concepts)

def test_new_prompt_or_source_cannot_resume_old_brief(tmp_path):
    ledger,result=authored(tmp_path);review(ledger)
    design=dict(brief=result.brief,concepts=result.concepts,selected_concept_id='A')
    with pytest.raises(ValueError,match='原始要求'):resume_authored(design,'new',raw_user_prompt='another theme')
    result.concepts[0]['authored_theme']['cueCss']+=' .new{opacity:1}'
    with pytest.raises(ValueError,match='源码'):reviewed_concepts(result.concepts)

def test_failed_provider_raw_saved_and_never_local_fallback(tmp_path,monkeypatch):
    from twobyteasr.provider_registry import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.provider_service import GLOBAL_PROVIDER_SERVICE
    monkeypatch.setattr(GLOBAL_PROVIDER_REGISTRY,'selection',lambda *a,**k:SimpleNamespace(provider='test',model='fake'))
    calls=[]
    class Client:
        def capabilities(self):return SimpleNamespace(vision=False)
        def complete(self,messages,**kwargs):calls.append((messages,kwargs));return '{invalid json original'
    monkeypatch.setattr(GLOBAL_PROVIDER_SERVICE,'client_for_stage',lambda *a,**k:Client())
    with pytest.raises(Exception):request_creative_options(SimpleNamespace(cues=[SimpleNamespace(id='x',text='字幕')]),'x','scope appended',{},raw_user_prompt='  Balatro\n原始要求 ',ledger_root=tmp_path)
    assert (tmp_path/'provider-original.txt').read_text('utf8')=='{invalid json original'
    saved=json.loads((tmp_path/'ledger.json').read_text('utf8'))
    assert saved['raw_user_prompt']=='  Balatro\n原始要求 '
    assert saved['status']=='failed' and len(calls)==1 and calls[0][1]['timeout']<=90
    context=saved['creative_context']
    assert 'Cubic 11' in context['bundled_fonts']
    assert context['material_direction']['living_type'] and context['current_feedback']
    sent=calls[0][0][0]['content']
    assert 'backgroundPositionY' in sent and 'repeat' in sent and '实体' in sent

def test_crystal_cannot_be_an_opaque_blue_renaming():
    with pytest.raises(ValueError,match='Crystal'):
        validate_material_contract(dict(material='crystal',selectors=[]),dict(cueHtml='<div class="blue"></div>',cueCss='.blue{background:#2388cc}'))

def test_current_negative_samples_are_not_positive_preferences():
    from twobyteasr.caption_design_trials import CaptionPreferences
    prefs=CaptionPreferences(Path(__file__).resolve().parents[1]/'docs/design/caption-preferences.json')
    assert all(r['user_rating']==3 and r['accepted'] is False for r in prefs.read()['trial_runs'])
    assert prefs.positive_references()==[]

def test_every_fresh_request_uses_authored_route(monkeypatch):
    from twobyteasr import studio_ai,caption_creative_pipeline
    sentinel=object();calls=[]
    monkeypatch.setattr(caption_creative_pipeline,'request_creative_options',lambda *a,**k:calls.append(k) or sentinel)
    assert studio_ai.request_web_theme_design(None,'x','Balatro',{'models':{}},raw_user_prompt=' exact raw ')==sentinel
    assert calls[0]['raw_user_prompt']==' exact raw '


def test_authored_route_honors_configured_cli_deadline_and_reports_stream(monkeypatch,tmp_path):
    from twobyteasr.provider_registry import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.provider_service import GLOBAL_PROVIDER_SERVICE
    monkeypatch.setattr(GLOBAL_PROVIDER_REGISTRY,'selection',lambda *a,**k:SimpleNamespace(provider='test',model='fake'))
    calls=[];events=[]
    class Client:
        def capabilities(self):return SimpleNamespace(vision=False)
        def complete(self,messages,**kwargs):
            calls.append(kwargs)
            kwargs['on_stream_event']('thinking','not copied into the phase record')
            kwargs['on_stream_event']('delta','{invalid')
            return '{invalid'
    monkeypatch.setattr(GLOBAL_PROVIDER_SERVICE,'client_for_stage',lambda *a,**k:Client())
    with pytest.raises(Exception):
        request_creative_options(SimpleNamespace(cues=[SimpleNamespace(id='x',text='字幕')]),'x','Balatro',
            {'models':{'ai_design_cli_timeout_seconds':300}},ledger_root=tmp_path,stage_event_callback=events.append)
    assert calls[0]['timeout']==300
    assert events[0]['timeout_seconds']==300 and events[-1]['output_chars']==8
    assert events[-1]['status']=='complete'
    assert 'not copied' not in json.dumps(events)
    assert (tmp_path/'provider-invocation.json').is_file()


@pytest.mark.parametrize('elapsed,expected_calls',[(292,2),(301,1)])
def test_metadata_repair_consumes_remaining_generation_budget(monkeypatch,tmp_path,elapsed,expected_calls):
    from twobyteasr import caption_creative_pipeline as pipeline
    from twobyteasr.provider_registry import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.provider_service import GLOBAL_PROVIDER_SERVICE
    from twobyteasr.ai_providers import AIProviderError
    monkeypatch.setattr(GLOBAL_PROVIDER_REGISTRY,'selection',lambda *a,**k:SimpleNamespace(provider='test',model='fake'))
    clock=[1000.];calls=[]
    monkeypatch.setattr(pipeline.time,'monotonic',lambda:clock[0])
    class Client:
        def capabilities(self):return SimpleNamespace(vision=False)
        def complete(self,messages,**kwargs):
            calls.append(kwargs)
            if len(calls)==1:clock[0]+=elapsed
            return '{}'
    monkeypatch.setattr(GLOBAL_PROVIDER_SERVICE,'client_for_stage',lambda *a,**k:Client())
    monkeypatch.setattr(pipeline,'accept_authored_set',lambda *a,metadata_repair,**k:metadata_repair([{'path':'candidates[0].name'}]))
    invoke=lambda:pipeline.request_creative_options(SimpleNamespace(cues=[SimpleNamespace(id='x',text='字幕')]),'x','三稿',
        {'models':{'ai_design_cli_timeout_seconds':300}},ledger_root=tmp_path)
    if elapsed>300:
        with pytest.raises(AIProviderError) as error:invoke()
        assert error.value.category=='provider_total_timeout'
    else:
        invoke();assert calls[-1]['timeout']==8
        assert (tmp_path/'metadata-invocation.json').is_file()
    assert len(calls)==expected_calls
