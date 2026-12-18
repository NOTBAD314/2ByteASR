import json

import pytest
from twobyteasr.projects.studio_project import SubtitleProject,StudioMedia,StudioCue
from twobyteasr.studio import studio_highlight_analyzer as analyzer


def fixture():
    return SubtitleProject(media=StudioMedia(path='record.flv',duration_ms=100000),cues=[
        StudioCue('before',1000,3000,'先前的内容。'),
        StudioCue('setup',20000,23000,'如果这次再不行就先休息。'),
        StudioCue('core',23500,27000,'没想到真的成功了！'),
        StudioCue('reply',28000,32000,'先不要着急，再仔细看看。'),
        StudioCue('after',50000,52000,'我们继续往前。')])


def test_ai_prompt_refs_and_real_boundaries_survive_whole_pipeline(monkeypatch):
    seen=[]
    class Provider:
        def complete(self,messages,**kwargs):
            seen.append(kwargs)
            payload=json.loads(messages[1]['content']);window=payload['windows'][0]
            assert payload['preferred_length_seconds']==[30,180]
            rows={row['text']:row for row in window['evidence'] if row['kind']=='subtitle'}
            a=rows['如果这次再不行就先休息。'];b=rows['先不要着急，再仔细看看。'];k=rows['没想到真的成功了！']
            return json.dumps({'candidates':[dict(candidate_id=window['candidate_id'],
                title='说好不行就休息，随后说成功了',clip_reason='保留准备放弃、成功反应和后续提醒。',
                evidence_refs=[a['id'],k['id'],b['id']],recommended_range={'start_ref':a['id'],'end_ref':b['id']},
                key_moment_ref=k['id'])]})
    monkeypatch.setattr(analyzer,'provider_for_stage',lambda *a,**kw:Provider())
    result=analyzer.analyze_highlights(fixture(),mode='subtitles',post=lambda:None,runtime_settings={})
    assert result['llm_status']=='completed'
    assert result['candidates'][0].clip_range==(20000,32000)
    assert result['candidates'][0].key_moment_ms==23500
    assert seen[0]['enable_thinking'] == 'high' and seen[0]['json_schema']
    assert seen[0]['reasoning_user_override'] is True
    assert not result['candidates'][0].user_confirmed


def test_empty_real_response_downgrades_without_using_raw_context_as_cut(monkeypatch):
    class Empty:
        def complete(self,*a,**kw):return ''
    monkeypatch.setattr(analyzer,'provider_for_stage',lambda *a,**kw:Empty())
    p=fixture();p.cues=p.cues[1:4]  # excerpt, neither surrounding boundary known
    result=analyzer.analyze_highlights(p,mode='subtitles',post=lambda:None,runtime_settings={})
    assert result['llm_status']=='local_fallback'
    assert result['candidates'] and all(c.clip_range is None for c in result['candidates'])
    assert all(c.origin=='local' for c in result['candidates'])


@pytest.mark.parametrize('vendor,base,model,expected', [
    ('deepseek', 'https://api.deepseek.com', 'deepseek-v4-flash',
     {'thinking': {'type': 'enabled'}, 'reasoning_effort': 'high'}),
    ('custom', 'https://openrouter.ai/api/v1', 'deepseek/deepseek-v4-pro',
     {'reasoning': {'effort': 'high'}, 'provider': {'require_parameters': True}}),
    ('bailian', 'https://dashscope.aliyuncs.com/compatible-mode/v1', 'qwen3-235b-a22b',
     {'enable_thinking': True}),
    ('openai', 'https://api.openai.com/v1', 'gpt-4.1-mini', None),
    ('custom', 'https://unknown.invalid/v1', 'test-chat', {}),
])
def test_highlight_request_wire(monkeypatch, vendor, base, model, expected):
    """Capture the actual serialized request, never send traffic or use user settings."""
    import requests
    from twobyteasr.providers import ai_providers, llm_adapter
    saved = json.dumps({'mode': 'off', 'dialect': 'auto', 'custom': {}})
    provider = ai_providers.OpenAICompatibleProvider(dict(provider=vendor, model=model, api_key='fixture',
        url=base+'/chat/completions', base_url=base, reasoning_profile=saved))
    monkeypatch.setattr(analyzer, 'provider_for_stage', lambda *a, **kw: provider)
    bodies = []

    def fake(url, **params):
        bodies.append(params['json'])
        res = requests.Response()
        res.status_code = 200
        res.headers['content-type'] = 'application/json'
        res._content = json.dumps({'choices': [{'finish_reason': 'stop', 'index': 0,
            'message': {'role': 'assistant', 'content': '{"candidates":[]}'}}]}).encode()
        return res

    monkeypatch.setattr(llm_adapter.network_policy, 'post', fake)
    result = analyzer.analyze_highlights(fixture(), mode='subtitles', post=fake, runtime_settings={})
    assert provider.endpoint['reasoning_profile'] == saved
    if expected is None:
        assert result['llm_status'] == 'local_fallback' and not bodies
        return
    assert result['llm_status'] == 'completed', result['llm_error']
    assert len(bodies) == 1 and not result['candidates']
    assert all(bodies[0].get(k) == v for k, v in expected.items()), bodies[0].keys()
    if not expected:
        assert '思考' in result['llm_error']


def test_setup_turn_beats_repeated_noise_and_greetings():
    project = fixture()
    project.cues = [StudioCue(str(i), 2000*i, 2000*i+1700, word) for i, word in enumerate(
        ['谢谢老板送的礼物！！', '卧槽！！', '哈哈哈！！', '66666！！', '欢迎来到直播间！！'])]
    assert not analyzer.discover_local_candidates(project, None)
    result = analyzer.analyze_highlights(project, mode='subtitles', runtime_settings={},
                                         post=lambda *a, **k: pytest.fail('no model call for chatter'))
    assert result['llm_status'] == 'no_signal' and not result['candidates']
    project.cues.extend([StudioCue('a', 50000, 52000, '我以为开箱子会掉金色装备。'),
                         StudioCue('b', 52500, 55000, '结果它只给了我一根葱。'),
                         StudioCue('c', 55500, 59000, '这个礼物正好拿来做饭。')])
    assert len(analyzer.discover_local_candidates(project, None)) == 1


@pytest.mark.parametrize('defect', ['no_key', 'empty_reason', 'cliffhanger', 'too_long', 'repeated'])
def test_editorial_pass_does_not_fill_the_quota_with_fragments(monkeypatch, defect):
    class Provider:
        def complete(self, messages, **kwargs):
            window = json.loads(messages[1]['content'])['windows'][0]
            refs = [row['id'] for row in window['evidence'] if row['kind'] == 'subtitle'
                    and 20000 <= row['start_ms'] < 32000]
            return json.dumps({'candidates': [dict(candidate_id=window['candidate_id'],
                title='反败为胜', clip_reason='非常精彩' if defect=='empty_reason' else '从准备休息到反败为胜',
                evidence_refs=refs, recommended_range={'start_ref':refs[0], 'end_ref':refs[-1]},
                key_moment_ref=None if defect=='no_key' else refs[1])]})
    monkeypatch.setattr(analyzer, 'provider_for_stage', lambda *a, **kw: Provider())
    p = fixture()
    if defect == 'cliffhanger':
        p.cues[3].text = '等一下，因为'
    if defect == 'repeated':
        for c in p.cues[1:4]:
            c.text = '没想到真的成功了！'
    result = analyzer.analyze_highlights(p, mode='subtitles', post=lambda:None, runtime_settings={},
                                         min_seconds=3, max_seconds=8 if defect=='too_long' else 180)
    assert result['llm_status'] == 'completed', result['llm_error']
    assert not result['candidates']
