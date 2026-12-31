"""Real local Qwen chat adapter with buffered responses, no service or credentials."""
import json
import unittest
from unittest.mock import patch

from requests import Response
from twobyteasr.providers import llm_config as cfg, network_policy, usage_ledger
from twobyteasr.providers.ai_providers import OpenAICompatibleProvider
from twobyteasr.subtitle_rules.sentence_refine import StudioCue, refine_cues_with_llm


class TestRequiredLocalSchema(unittest.TestCase):
    def setUp(self):
        for owner, key, value in (
            (cfg, 'read_saved_api_key', lambda *a, **kw: ''),
            (cfg, 'read_scoped_api_key', lambda *a, **kw: ('', 'fixture')),
            (cfg, 'resolve_api_key', lambda *a, **kw: ('', 'fixture')),
            (usage_ledger, 'enqueue', lambda *a, **kw: None),
            (network_policy, 'post', self.send),
            (network_policy, 'get', self.unexpected),
        ):
            handle = patch.object(owner, key, value, create=owner is cfg)
            handle.start()
            self.addCleanup(handle.stop)
        self.settings = {'models': {'ai_service': 'custom'}}
        self.root = 'http://127.0.0.1:1234/proxy/v1'
        cfg.update_active_profile(self.settings, stage='group', base_url=self.root+'/models/',
                                  model='qwen/qwen3.5-9b', protocol='openai_compatible_chat', unified=False)
        self.seen = []

    def unexpected(self, *a, **kw):
        raise AssertionError('unexpected lookup')

    def send(self, url, **kw):
        body = kw['json']
        cue = json.loads(body['messages'][-1]['content'])['cues'][0]['cue_id']
        stream = bool(body.get('stream'))
        self.seen.append((cue, (body.get('response_format') or {}).get('type'), stream))
        self.assertEqual(url, self.root+'/chat/completions')
        response = Response()
        response.url = url
        response._content_consumed = True
        response.status_code = 400 if cue == 'c1' else 200
        response.headers['Content-Type'] = 'application/json'
        if cue == 'c1':
            raw = json.dumps({'error': {'message': 'response_format json_schema not supported'}})
        else:
            answer = json.dumps({'results': [{'cue_id': cue, 'action': 'keep'}]})
            choice = {'index': 0, 'finish_reason': 'stop',
                      ('delta' if stream else 'message'): {'content': answer}}
            raw = json.dumps({'choices': [choice]})
            if stream:
                response.headers['Content-Type'] = 'text/event-stream'
                raw = 'data: ' + raw + '\n\ndata: [DONE]\n\n'
        response._content = raw.encode()
        return response

    def test_following_batch_keeps_schema(self):
        cues = [StudioCue('c'+str(i), i*6000, i*6000+4000, '今天天气很好我们继续出发',
                          speaker_id='S00') for i in (1, 2)]
        real = OpenAICompatibleProvider.complete
        for stream in (False, True):
            def deliver(client, messages, **kw):
                kw['on_stream_event'] = (lambda *_: None) if stream else None
                return real(client, messages, **kw)
            self.seen.clear()
            with self.subTest(stream=stream), patch.object(OpenAICompatibleProvider, 'complete', deliver):
                result = refine_cues_with_llm(cues, runtime_settings=self.settings, batch_size=1,
                                              max_elapsed_seconds=8)
                self.assertEqual(self.seen, [('c1', 'json_schema', stream), ('c2', 'json_schema', stream)])
                self.assertEqual(result.results['c1']['category'], 'json_mode_unsupported')
                self.assertIn('保留原文', result.results['c1']['error'])
                self.assertEqual(result.results['c2']['status'], 'validated')

    def test_plain_required_format_error(self):
        client = OpenAICompatibleProvider(cfg.endpoint_from_settings(self.settings, 'group', prefer_role=True))
        request = [{'role': 'user', 'content': json.dumps({'cues': [{'cue_id': 'c1'}]})}]
        from twobyteasr.providers.llm_adapter import LLMRequestError
        with self.assertRaises(LLMRequestError) as error:
            client.complete(request, stage='polished', json_schema={'type': 'object'})
        self.assertEqual(error.exception.category, 'request_rejected')
        self.assertEqual(self.seen, [('c1', 'json_schema', False)])


if __name__ == '__main__':
    unittest.main(verbosity=2)
