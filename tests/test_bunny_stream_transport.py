"""Native Bunny chat SSE contract, without contacting an endpoint."""
import json
from types import SimpleNamespace
import pytest

from twobyteasr.providers import ai_providers, network_policy
from twobyteasr.providers.provider_stream import chat_body, StreamProtocolError


def wire(packet):
    return ('data: '+json.dumps(packet,ensure_ascii=False)+'\n\n').encode()


def event(reason=None, **delta):
    return wire(dict(choices=[dict(index=0,delta=delta,finish_reason=reason)]))


def call(i, name=None, arg='', ident=None):
    return dict(index=i, type='function', id=ident, function=dict(name=name,arguments=arg))


DONE = b'data: [DONE]\n\n'
FIRST = event(tool_calls=[call(0,'select_cue',ident='x')])
ARGS = event(tool_calls=[call(0,arg='{"number":1}')])
END = event('tool_calls')
USAGE = dict(prompt_tokens=20,completion_tokens=31,total_tokens=51)
TAIL = wire(dict(choices=[],usage=USAGE)) + DONE


def test_interleaved_and_private():
    raw = (event(reasoning_content='private')+event(content='先看看')+FIRST
           +event(tool_calls=[call(1,'look','{','y'),call(0,arg='{"number"')])
           +event(tool_calls=[call(0,arg=':3}'),call(1,arg='}')])+END+TAIL)
    reply,diag,events = {},{},[]
    assert chat_body((bytes([b]) for b in raw),diag,lambda *a:events.append(a),native_reply=reply)=='[tool_calls]'
    assert reply['reasoning_content']=='private' and reply['content']=='先看看'
    assert [item['id'] for item in reply['tool_calls']]==['x','y']
    assert [json.loads(item['function']['arguments']) for item in reply['tool_calls']]==[dict(number=3),{}]
    assert 'private' not in str((diag,events)) and 'number' not in str(events)
    assert ('delta','先看看') in events and diag['total_tokens']==51


@pytest.mark.parametrize('data',[
    FIRST+ARGS+END, FIRST+ARGS+DONE, FIRST+ARGS+event('length')+TAIL,
    FIRST+ARGS+event('stop')+TAIL, FIRST+END+TAIL, FIRST+ARGS+END+ARGS+TAIL, END+TAIL,
    FIRST+event(tool_calls=[call(0,arg='[]')])+END+TAIL,
    FIRST+event(tool_calls=[call(0,arg='{')])+END+TAIL,
    FIRST+ARGS+event(tool_calls=[call(1,'look','{}','x')])+END+TAIL,
    FIRST+event(tool_calls=[call(0,'look','{}','x')])+END+TAIL,
    FIRST+event(tool_calls=[call(0,'select_cue','{}','z')])+END+TAIL,
    event(tool_calls=[call(1,'look','{}','x')])+END+TAIL,
    event(tool_calls=[call(0,'look','{}')])+END+TAIL,
])
def test_no_partial_execution(data):
    reply = {}
    with pytest.raises(StreamProtocolError):
        chat_body([data],{},native_reply=reply)
    assert not reply


@pytest.mark.parametrize('mode',['text','tools','buffered','cancel'])
def test_broker(monkeypatch, mode):
    requests = []
    response = event(reasoning_content='private')+event(content='下一步')
    response += event('stop')+TAIL if mode=='text' else FIRST+ARGS+END+TAIL
    if mode=='buffered':
        response = json.dumps(dict(usage=USAGE,choices=[dict(finish_reason='tool_calls',
             message=dict(content='下一步',reasoning_content='private',
                          tool_calls=[dict(id='x',type='function',function=dict(name='select_cue',
                                                                                 arguments='{"number":1}'))]))])).encode()

    def post(url,**kwargs):
        if kwargs['json']['max_tokens']==16:
            from requests import Response
            probe = Response()
            probe.status_code = 200
            probe._content = b'{"choices":[{"message":{"content":"2ByteASR_OK"},"finish_reason":"stop"}]}'
            return probe
        requests.append(kwargs['json'])
        mime = 'application/json' if mode=='buffered' else 'text/event-stream'
        return SimpleNamespace(status_code=200,headers={'Content-Type':mime},
            iter_content=lambda **kw:[response[:25],response[25:]],close=lambda:None)

    monkeypatch.setattr(network_policy,'post',post)
    provider=ai_providers.provider_for_stage(dict(models=dict(polish_provider='deepseek',
        polish_model='deepseek-flash',polish_base_url='https://api.deepseek.com',polish_api_key='test')),'polish')
    events,diag,reply=[],{},{}

    def run():
        return provider.complete([dict(role='user',content='选第一句')], stage='bunny_chat',
            operation_kind='bunny_chat', request_diagnostics=diag, native_reply=reply,
            extra_body=dict(tools=[dict(type='function',function=dict(name='select_cue'))]),
            enable_thinking='high', on_stream_event=lambda *a:events.append(a),
            cancel_check=lambda:mode=='cancel' and ('delta','下一步') in events,timeout=10)
    if mode=='cancel':
        with pytest.raises(Exception) as exc:
            run()
        assert exc.value.category=='cancelled' and not reply
        return
    assert run()==('下一步' if mode=='text' else '[tool_calls]')
    assert len(requests)==1 and requests[0]['tools'] and requests[0]['stream_options']['include_usage']
    assert reply['reasoning_content']=='private'
    if mode!='text':
        assert reply['tool_calls'][0]['function']['arguments']=='{"number":1}'
    assert diag['total_tokens']==51 and ('delta','下一步') in events
    assert 'private' not in str((events,diag,provider.invocation_trace()))
