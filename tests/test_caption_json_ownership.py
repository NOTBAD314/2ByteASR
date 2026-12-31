"""Offline unit checks for ambiguous caption replies. No settings or transport."""
import json
import unittest
from types import SimpleNamespace

import subtitle_core  # noqa: F401 - initialise the production correction facade first
from twobyteasr.providers import ai_journal
from twobyteasr.providers.ai_providers import AIProviderError, _extract_json_object, _extract_cli_text
from twobyteasr.providers.response_json import AmbiguousResponse, check_review_ids
from twobyteasr.providers.strict_tool_output import checked
from twobyteasr.subtitle_rules.correction import parse_qwen_object
from twobyteasr.subtitle_rules.polishing import POLISH_SCHEMA, _validate_polish_response
from twobyteasr.subtitle_rules.sentence_refine_contract import RefineError, parse_response, decode_boundary_ids


class TestCaptionReply(unittest.TestCase):
    def test_duplicate_keys_never_recover_last_value(self):
        for raw in (
            r'{"checked_ids":[],"checked\u005fids":[1],"cues":[]}',
            '{"checked_ids":[1,2],"cues":[{"id":2,"id":1,"edits":[]}]}',
            '{"checked_ids":[1],"cues":[{"id":1,"edits":[],"edits":[]}]}',
            r'{"checked_ids":[1],"cues":[{"id":1,"edits":[{"to":"A","\u0074o":"B"}]}]}',
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(AIProviderError) as error:
                    _extract_json_object(raw)
                self.assertEqual(error.exception.category, 'ambiguous_response')
                self.assertFalse(hasattr(error.exception, 'partial'))
                with self.assertRaises(AIProviderError):
                    _extract_cli_text(raw)
                with self.assertRaises(AIProviderError):
                    checked(raw, POLISH_SCHEMA)
                for wrapped in (raw, '示例\n' + raw, '```json\n' + raw + '\n```',
                                json.dumps(raw)):
                    with self.assertRaises(AmbiguousResponse):
                        parse_qwen_object(wrapped)

    def test_no_inner_or_alternative_answer(self):
        for raw in ('{"x":{"checked_ids":[1],"cues":[]}', '{} {}', '{"x":NaN}'):
            with self.assertRaises(ValueError):
                parse_qwen_object(raw)

    def test_ids_before_alias_or_integer_conversion(self):
        for row in ({}, {'id': True}, {'id': 1.0}, {'id': []}, {'id': 2},
                    {'id': 1, 'cue_id': 2}, {'id': True, 'cue_id': 1}):
            for shape in ('edits', 'cues'):
                with self.subTest(row=row, shape=shape), self.assertRaises(AIProviderError):
                    check_review_ids({'checked_ids': [1], shape: [row]}, [1])
        for receipt in ([], [2], [1.0], [True], [1, 1], None):
            with self.assertRaises(AIProviderError):
                check_review_ids({'checked_ids': receipt, 'cues': []}, [1])

    def test_compatibility(self):
        raw = r'{"checked\u005fids":[1],"cues":[{"cue_id":1,"edits":[]}]}'
        segments = [SimpleNamespace(segment_id=1, text='例')]
        for src in (raw, json.dumps(raw), '前文 ' + raw + ' 後文'):
            value = _validate_polish_response(parse_qwen_object(src), segments, 0)
            self.assertEqual(value['cues'], [{'id': 1, 'edits': []}])
        quoted = {'text': '括號 } " \\ \n 😀'}
        self.assertEqual(_extract_json_object(json.dumps(quoted)), quoted)

    def test_local_checks_do_not_change_journal_key(self):
        adapter = SimpleNamespace(endpoint={'model': 'fixture'}, provider_id='custom')
        def key(options):
            return ai_journal.question([], {}, options, adapter, 'fixture')[0]
        self.assertEqual(key({}), key({'_review_ids': (1, 2)}))

    def test_unhashable_action_is_a_single_failed_row(self):
        from twobyteasr.subtitle_rules.sentence_refine import StudioCue, _refine_cues
        from twobyteasr.projects.studio_runtime_state import encode_snapshot
        import marshal

        cues = [StudioCue(key, i * 6000, i * 6000 + 4000, '今天天气很好我们继续出发',
                          speaker_id='S00') for i, key in enumerate(('c1', 'c2'))]
        for invalid in ([], {}, None, True):
            calls = []

            def answer(*args, **kwargs):
                calls.append(1)
                return json.dumps({'results': [{'cue_id': 'c1', 'action': 'keep'},
                                               {'cue_id': 'c2', 'action': invalid}]})

            result = _refine_cues(cues, None, SimpleNamespace(complete=answer), None, 2, 1, 'zh',
                                  required_schema=True)
            self.assertEqual(calls, [1])
            self.assertEqual([a.cue_id for a in result.actions], ['c1'])
            self.assertEqual(set(result.failed_cue_ids), {'c2'})
            self.assertEqual(result.results['c1']['status'], 'validated')
            self.assertEqual(result.results['c2']['category'], 'structure_error')
            self.assertEqual(marshal.loads(encode_snapshot(result.requests)), result.requests)

    def test_refine_identity_and_nested_ambiguity(self):
        with self.assertRaises(RefineError):
            parse_response('{"results":[{"cue_id":"c1","meta":{"cue_id":"x","k":1,"k":2}}]}')
        with self.assertRaises(RefineError):
            parse_response('{"results":[{"cue_id":"c1","_candidate_cue_ids":"c2"}]}')
        rows, _ = parse_response('{"results":[{"cue_id":"a","cue_id":"b","action":"keep"}]}')
        self.assertEqual(rows[0]['_candidate_cue_ids'], ['a', 'b'])
        self.assertIs(type(rows[0]), dict)
        with self.assertRaises(RefineError):
            decode_boundary_ids({'break_after': ['b'], 'split_after_chars': [1.0]}, {'b': 1})


if __name__ == '__main__':
    unittest.main(verbosity=2)
