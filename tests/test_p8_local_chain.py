"""End-to-end synthetic discovery + OpenAI-compatible subtitle contracts, no sockets."""
import copy
import json
from types import SimpleNamespace

import pytest
import requests
import subtitle_core
from twobyteasr.providers import llm_config as cfg, model_discovery, network_policy, llm_adapter
from twobyteasr.providers.ai_providers import OpenAICompatibleProvider, AIProviderError
from twobyteasr.providers.llm_adapter import LLMRequestError
from twobyteasr.subtitle_rules.grouping import GROUPING_SCHEMA
from twobyteasr.subtitle_rules.sentence_refine import REFINE_SCHEMA
from twobyteasr.glossary import proofread_moves

MODEL = 'Org/Qwen3.5-9B:Q4_K_M'
STAGES = ['grouped', 'sentence_refine', 'polished', 'studio_proofread_sentences', 'studio_translation_proofread']
ANSWERS = [{'groups': [{'ids': ['c1']}]}, {'results': [{'cue_id': 'c1', 'action': 'keep'}]},
           {'checked_ids': [1], 'cues': []}, {'moves': []}, {'changes': []}]
ERRORS = (AIProviderError, LLMRequestError)


def response(url, payload, status=200, stream=False):
    r = requests.Response()
    r.url, r.status_code, r.encoding = url, status, 'utf-8'
    r.headers['Content-Type'] = 'text/event-stream' if stream else 'application/json'
    r._content = (payload if stream else json.dumps(payload, ensure_ascii=False)).encode()
    r._content_consumed = True
    return r


@pytest.fixture
def wire(monkeypatch):
    w = SimpleNamespace(calls=[], gets=[], answers=[], cancelled=False)
    monkeypatch.setattr(cfg, 'read_scoped_api_key', lambda *a, **k: ('', 'fixture'))
    monkeypatch.setattr(model_discovery, '_cache', {})
    monkeypatch.setattr(llm_adapter, '_RESPONSE_FORMAT_REJECTED', set())

    monkeypatch.setattr(llm_adapter, '_STREAM_USAGE_REJECTED', set())

    def get(url, **kw):
        w.gets.append(url)
        assert 'Authorization' not in kw['headers']
        return response(url, {'data': [{'id': MODEL}]})

    def post(url, **kw):
        body = copy.deepcopy(kw['json'])
        w.calls.append((url, body))
        mode, value = w.answers.pop(0)
        if mode == 'blocks':
            return response(url, {'choices':[{'finish_reason':'stop','message':{
                'reasoning_content':'{"fake":true}',
                'content':[{'type':'reasoning','text':'{"fake":true}'},
                           {'type':'text','text':json.dumps(value)}]}}]})
        if mode == 'usage':
            return response(url, {'error': {'message': 'stream_options include_usage not supported'}}, 400)
        if mode == 'reject':
            return response(url, {'error': {'message': 'response_format json_schema is not supported'}}, 400)
        if mode == 'cancel':
            w.cancelled = True
        reason = '{"moves":[{"line":999}],"results":[{"cue_id":"decoy"}]}'
        text = '' if mode == 'reason' else json.dumps(value, ensure_ascii=False)
        finish = 'length' if mode == 'length' else 'stop'
        if body.get('stream'):
            parts = [({'reasoning_content': reason}, None), ({'content': text}, None), ({}, finish)]
            chunks = [json.dumps({'choices': [{'index': 0, 'delta': d, 'finish_reason': f}]}) for d,f in parts]
            return response(url, ''.join('data: '+v+'\n\n' for v in chunks+['[DONE]']), stream=True)
        return response(url, {'choices': [{'index': 0, 'message': {'role': 'assistant', 'content': text,
                         'reasoning_content': reason}, 'finish_reason': finish}]})

    monkeypatch.setattr(network_policy, 'get', get)
    monkeypatch.setattr(network_policy, 'post', post)
    return w


def client(w, base='http://localhost:11434/proxy/v1/models/', provider='ollama'):
    record = model_discovery.discover(provider, base, '', force=True)['records'][0]
    assert record['id'] == MODEL
    settings = {'models': {'group_provider': provider, 'group_base_url': base, 'group_model': record['id']}}
    endpoint = cfg.endpoint_from_settings(settings, 'group', prefer_role=True)
    assert endpoint['model'] == MODEL
    assert endpoint['url'] == w.gets[-1].removesuffix('/models')+'/chat/completions'
    return OpenAICompatibleProvider(endpoint)


def call(c, w, stage, stream=False, **kw):
    answer = ANSWERS[STAGES.index(stage)]
    schema = {'grouped': GROUPING_SCHEMA, 'sentence_refine': REFINE_SCHEMA,
              'studio_proofread_sentences': proofread_moves.SCHEMA}.get(stage)
    return c.complete([{'role':'user','content':'合成字幕 c1'}], stage=stage,
                      json_schema=schema or {'type':'object','properties':{k:{'type':'array'} for k in answer}},
                      max_tokens=512, temperature=0, timeout=(1,2), cancel_check=lambda: w.cancelled,
                      on_stream_event=(lambda *a: None) if stream else None, **kw)


@pytest.mark.parametrize('provider,root', [('ollama','http://127.0.0.1:11434/v1'),
    ('local','http://localhost:8090/openai/v1'),('custom','https://[::1]:8111/sub/api/v1')])
@pytest.mark.parametrize('suffix', ['/models/', '/chat/completions/', ''])
def test_paths(wire, provider, root, suffix):
    c = client(wire, root+suffix, provider)
    assert wire.gets == [root+'/models']
    for stage, answer in zip(STAGES, ANSWERS):
        wire.answers.append(('ok',answer))
        assert json.loads(call(c,wire,stage)) == answer
        url, body = wire.calls[-1]
        assert (url,body['model']) == (root+'/chat/completions', MODEL)
        assert body['response_format']['json_schema']['name'] == stage
    assert len(wire.calls)==5


@pytest.mark.parametrize('stage',STAGES)
@pytest.mark.parametrize('stream',[False,True])
@pytest.mark.parametrize('mode',['reason','length','reject','cancel','before'])
def test_one_attempt(wire,stage,stream,mode):
    c=client(wire)
    wire.cancelled=mode=='before'
    wire.answers=[(mode,ANSWERS[STAGES.index(stage)]),('ok',{'retry':True})]
    with pytest.raises(ERRORS) as e:
        call(c,wire,stage,stream,structured_retry_system_prompt='return JSON')
    assert len(wire.calls)==(0 if mode=='before' else 1)
    if mode in ('cancel','before'):
        assert e.value.category=='cancelled'
    elif mode=='reason':
        assert e.value.category=='reasoning_only'
    elif mode=='length':
        assert 'truncat' in e.value.category
    if wire.calls:
        assert wire.calls[0][1]['response_format']['type']=='json_schema'


@pytest.mark.parametrize('failure',['length','reject','reason'])
def test_batch(wire,monkeypatch,failure):
    c=client(wire)
    from twobyteasr.providers import ai_providers
    monkeypatch.setattr(ai_providers,'provider_for_stage',lambda *a:c)
    monkeypatch.setattr(proofread_moves,'BATCH',1)
    wire.answers=[('ok',{'moves':[{'line':1,'kind':'drop','why':'合成建議'}]}),(failure,{'moves':[]})]
    lines=[('c1','A',0,1000,'第一句'),('c2','A',1000,2200,'第二句')]
    original=copy.deepcopy(lines)
    found,failed=proofread_moves.ask(lines,{},SimpleNamespace(raise_if_cancelled=lambda:None))
    assert set(found)=={'c1'} and len(failed)==1
    assert len(wire.calls)==2 and lines==original
    wire.answers=[('ok',{'moves':[{'line':1,'kind':'drop','why':'人工重試'}]})]
    pending=[r for r in lines if r[0] not in found]
    assert [r[0] for r in pending]==['c2']
    manual,errors=proofread_moves.ask(pending,{},SimpleNamespace(raise_if_cancelled=lambda:None))
    assert not errors and set(manual)=={'c2'} and len(wire.calls)==3
    assert lines==original and set(found)=={'c1'}


@pytest.mark.parametrize('stage', STAGES)
def test_reject_usage_option(wire, stage):
    c=client(wire)
    wire.answers=[('usage',{}),('ok',ANSWERS[STAGES.index(stage)])]
    with pytest.raises(ERRORS):
        call(c,wire,stage,True)
    assert len(wire.calls)==1


@pytest.mark.parametrize('mode',['ok','reason','length','reject','cancel'])
@pytest.mark.parametrize('stage',['grouped','sentence_refine'])
def test_bounded_transport(wire,stage,mode):
    c=client(wire)
    answer=ANSWERS[STAGES.index(stage)]
    diag={}
    wire.answers=[(mode,answer)]
    if mode=='ok':
        assert json.loads(call(c,wire,stage,request_diagnostics=diag))==answer
    else:
        with pytest.raises(ERRORS) as e:
            call(c,wire,stage,request_diagnostics=diag)
        if mode=='cancel':
            assert e.value.category=='cancelled'
    assert len(wire.calls)==1


def test_real_refine(wire,monkeypatch):
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.providers import ai_providers
    from twobyteasr.subtitle_rules.sentence_refine import refine_cues_with_llm
    c=client(wire)
    settings={'models':{'ai_service':'custom','group_provider':'ollama','group_base_url':c.endpoint['base_url'],'group_model':MODEL}}
    assert ai_providers.transport_for_stage(settings,'group') == ai_providers.AITransport.OPENAI_COMPATIBLE
    cues=[StudioCue('c1',0,3000,'今天天气很好我们继续出发')]
    before=copy.deepcopy(cues)
    wire.answers=[('ok',dict(results=[dict(cue_id='c1',action='keep')]))]
    result=refine_cues_with_llm(cues,runtime_settings=settings,
                                max_attempts=1,max_extra_calls=0,max_elapsed_seconds=10)
    assert len(wire.calls)==1 and result.llm_status=='completed',result
    assert result.actions[0].cue_id=='c1' and result.actions[0].action=='keep'
    assert cues==before


@pytest.mark.parametrize('stage',STAGES)
def test_nonlocal_defaults(wire,stage):
    sent=[]
    def capture(*a,**kw):
        sent.append(kw)
        return '{}'
    cloud='https://relay.invalid/api/v1'
    c=OpenAICompatibleProvider(dict(provider='custom',model=MODEL,base_url=cloud,api_key='',
        url=cfg.endpoint_url(cloud,'openai_compatible_chat')),sender=capture)
    call(c,wire,stage,structured_retry_system_prompt='keep')
    assert sent[0]['response_format']=={'type':'json_object'}
    assert sent[0]['structured_retry_system_prompt']=='keep'
    assert not sent[0].get('require_response_format')
    assert cfg.default_protocol('openai','https://api.openai.com/v1')=='responses'
    assert cfg.endpoint_requires_key(c.endpoint) and not wire.calls


@pytest.mark.parametrize('mode',['ok','reject','length','reason'])
def test_broker_pipeline(wire,mode,monkeypatch):
    from twobyteasr.projects.studio_project import StudioCue,StudioMedia,SubtitleProject
    from twobyteasr.glossary.studio_glossary_service import preview_glossary_correction
    from twobyteasr.glossary.terminology import GlossarySnapshot
    from twobyteasr.subtitle_rules.sentence_refine import refine_cues_with_llm
    from twobyteasr.recognition.service import CancellationToken
    from twobyteasr.providers.ai_providers import transport_for_stage,AITransport
    root='http://localhost:8080/reverse/compat/v1'
    pasted=root+'/models/'
    listing=OpenAICompatibleProvider(dict(provider='custom',model='',base_url=pasted,
                  url=cfg.chat_completion_url(pasted),api_key=''))
    assert listing.discover_models(refresh=True)==(MODEL,)
    assert wire.gets==[root+'/models']
    settings={'models':{'ai_service':'custom'},'switches':{'unified_glm_processing':False}}
    for role in ('group','polish'):
        cfg.update_active_profile(settings,stage=role,base_url=pasted,model=MODEL,
                                  protocol='openai_compatible_chat',unified=False)
        settings['models'][role+'_max_output_tokens']=4096
        assert transport_for_stage(settings,role)==AITransport.OPENAI_COMPATIBLE
    text='今天天气很好我们继续出发'
    cue=StudioCue('c1',0,4000,text,speaker_id='S00',evidence_refs=['ev'])
    alternate=text.replace('天气','天启')
    evidence=dict(primary_source='moss-host',text=text,moss_text=text,firered_text=alternate,
                  qwen_asr_text=alternate,start_ms=0,end_ms=4000,speaker_id='S00',words=[
                  dict(text=text[:6],start_ms=0,end_ms=1800),dict(text=text[6:],start_ms=2100,end_ms=4000)])
    project=SubtitleProject(project_id='p8-'+mode,media=StudioMedia('synthetic.mp4',duration_ms=4000),cues=[cue],asr_evidence={'ev':evidence})
    project.generation_metadata['language']={'code':'zh'}
    project.validate()
    before=copy.deepcopy(project.cues)
    wire.answers=[('ok',{'results':[{'cue_id':'c1','action':'split','split_after_chars':[5]}]})]
    outcome=refine_cues_with_llm(project.cues,project=project,runtime_settings=settings,
                                max_attempts=1,max_extra_calls=0,max_elapsed_seconds=10)
    assert len(wire.calls)==1 and outcome.llm_status=='completed',outcome.llm_error
    assert outcome.actions[0].split_after_chars==[5]
    wire.answers=[(mode,{'checked_ids':[1],'cues':[{'id':1,'edits':[dict(
        type='asr_correction',start=2,end=4,evidence='合成回覆',**{'from':'天气','to':'天启'})]}]})]
    result=preview_glossary_correction(project,['c1'],GlossarySnapshot(),settings,
                                      interactive=True,write_diagnostic=False)
    print('review',len(wire.calls),len(result.hits),result.receipt.get('empty_state'),
          result.receipt.get('request_errors'))
    assert len(wire.calls)==2
    assert bool(result.hits)==(mode=='ok')
    if mode=='ok':
        assert len(result.hits)==1
        hit=result.hits[0]
        a,b=hit.span
        assert text[:a]+hit.replacement+text[b:]==alternate
    else:
        assert result.receipt['failed_cues'][0]['cue_id']=='c1'
    assert project.cues==before
    wire.answers=[(mode,{'moves':[{'line':1,'kind':'drop','why':'合成建議'}]})]
    found,failed=proofread_moves.ask([('c1','S',0,4000,cue.text)],settings,CancellationToken(), project_id=project.project_id)
    assert bool(found)==(mode=='ok') and bool(failed)==(mode!='ok')
    assert len(wire.calls)==3
    assert project.cues==before
    for (url,body),stage in zip(wire.calls,['sentence_refine','polished','studio_proofread_sentences']):
        assert url==root+'/chat/completions' and body['model']==MODEL
        assert body['response_format']['json_schema']['name']==stage
        print(mode,stage,url,body['model'],bool(body.get('stream')),flush=True)


def test_discovery_cancel(wire):
    c=client(wire)
    wire.gets.clear()
    with pytest.raises(AIProviderError) as exc:
        c.discover_models(refresh=True,cancel_check=lambda:True)
    assert exc.value.category=='cancelled' and not wire.gets
    with pytest.raises(AIProviderError) as exc:
        c.discover_models(refresh=True,cancel_check=lambda:bool(wire.gets))
    assert exc.value.category=='cancelled' and len(wire.gets)==1 and not wire.calls


@pytest.mark.parametrize('stage',STAGES)
def test_content_blocks_and_explicit_second_action(wire,stage):
    c=client(wire)
    value=ANSWERS[STAGES.index(stage)]
    wire.answers=[('reason',{}),('blocks',value)]
    with pytest.raises(ERRORS) as err:
        call(c,wire,stage,structured_retry_system_prompt='return JSON',structured_retry_max_tokens=(1024,2048))
    assert err.value.category=='reasoning_only' and len(wire.calls)==1
    assert json.loads(call(c,wire,stage))==value and len(wire.calls)==2
    assert all(body['max_tokens']==512 for _,body in wire.calls)


@pytest.mark.parametrize('stream',[False,True])
def test_local_alias_and_shared_format_cache(wire,stream):
    base='http://127.0.0.1:1234/prefix/v1/chat/completions'
    c=OpenAICompatibleProvider(dict(provider='lmstudio',base_url=base,model='private-local-alias',
        protocol='openai_compatible_chat',api_key='',url=cfg.chat_completion_url(base)))
    llm_adapter._RESPONSE_FORMAT_REJECTED.add(('lmstudio',base,'json_schema','private-local-alias','grouped'))
    wire.answers=[('reject',{}),('ok',ANSWERS[0])]
    with pytest.raises(ERRORS):
        call(c,wire,'grouped',stream)
    assert len(wire.calls)==1
    assert json.loads(call(c,wire,'grouped',stream))==ANSWERS[0]
    assert all(url==base and body['response_format']['type']=='json_schema' for url,body in wire.calls)
