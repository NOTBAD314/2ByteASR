"""Flash /beta strict tool replies reduced to their structural boundary. No transport required."""
import json

import pytest

from twobyteasr.providers.ai_providers import AIProviderError
from twobyteasr.providers.strict_tool_output import checked
from twobyteasr.subtitle_rules import refined_translation as rt
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject


class Reply:
    def __init__(self, text):
        self.text = text
        self.calls = 0

    def structured_complete(self, messages, schema, **kwargs):
        self.calls += 1
        return checked(self.text, schema)


def review(text, *, stopped=False):
    response = Reply(text)
    try:
        return rt._call(response, rt.reflect_messages([('a', '甲', 'A'), ('b', '乙', 'B')], label='English'),
                        rt.REFLECT_SCHEMA, timeout=2, cancel_check=lambda: stopped, operation='reflect')
    finally:
        assert response.calls == 1


REVIEW = '{"items":[{"id":"a","issues":["语气"]},{"id":"b","issues":[]}]}'


def test_only_one_redundant_terminator_on_a_complete_review():
    assert review(REVIEW + '}') == json.loads(REVIEW)
    assert review(REVIEW + ']}') == json.loads(REVIEW)
    assert review(REVIEW) == json.loads(REVIEW)
    with pytest.raises(AIProviderError):       # the general tool parser still rejects bad JSON
        checked(REVIEW + '}', rt.REFLECT_SCHEMA)
    with pytest.raises(AIProviderError):
        review(REVIEW + '}', stopped=True)


@pytest.mark.parametrize('bad', [
    REVIEW + '}}', REVIEW + ']}]}', REVIEW[:-1], REVIEW + REVIEW, 'extra ' + REVIEW + '}',
    REVIEW.replace('"b"', '"a"') + '}', REVIEW.replace('"b"', '"other"') + '}',
    REVIEW.replace('[]', 'false') + '}', REVIEW.replace('"id":"a"', '"id":"x","id":"a"') + '}',
    '{"items":[{"id":"a","issues":[]}]} extra }', '{"items":[{"id":"a","issues":[]}]}}',
])
def test_a_damaged_receipt_does_not_authorize_a_guess_or_a_retry(bad):
    with pytest.raises(AIProviderError):
        review(bad)


def test_polish_recovery_still_checks_line_ownership():
    batch = [('a', '青山很远', 'far'), ('b', '黄河很长', 'long')]
    messages = rt.polish_messages(batch, {'a': ['短'], 'b': ['短']}, label='English')
    response = Reply('{"items":[{"id":"a","source_head":"黄河很长","translation":"long"},'
                     '{"id":"b","source_head":"青山很远","translation":"far"}]}}')
    payload = rt._call(response, messages, rt.POLISH_SCHEMA, timeout=2, cancel_check=lambda: False, operation='polish')
    assert response.calls == 1
    assert rt.parse_polished(payload, ['a', 'b'], sources=[row[:2] for row in batch]) == {}


def test_cache_only_applies_successful_polish_and_never_sends_unfinished_lines():
    from tests.test_refined_translation import make_project, Provider
    p = make_project()
    cache = {}
    kwargs = dict(target='zh-Hans', mode='refined', cache=cache)
    original = st.translate(p, None, Provider(), **kwargs)
    assert original.refine.polished and original.translations['c0'].text == '走了！'
    client = Provider()
    again = st.translate(p, None, client, cache_only=True, **kwargs)
    assert not client.calls and not again.refine.requests
    assert again.refine.cache_hits == 4
    assert {k: v.text for k, v in again.translations.items()} == {k: v.text for k, v in original.translations.items()}
    for key in list(cache):
        if key.startswith('refine:') and cache[key]['text'] == '走了！':
            del cache[key]
    partial = st.translate(p, None, client, cache_only=True, **kwargs)
    assert partial.refine.kept_literal == {'c0': 'cache_miss'}
    assert partial.refine.cache_hits == 3 and not client.calls


def test_long_rows_own_their_numbers_and_names_through_all_three_steps(tmp_path):
    n = 72
    project = SubtitleProject(media=StudioMedia(path='demo.mp4', duration_ms=n * 2000),
        cues=[StudioCue(f'k{i}', i*2000, i*2000+1600, f'蓝港的第{201+i}号船到了') for i in range(n)])
    project.generation_metadata['language'] = {'code': 'zh'}
    groups = []
    from twobyteasr.providers import usage_ledger

    class Table:
        provider_id = 'offline'
        model = 'offline'

        def structured_complete(self, messages, schema, **kwargs):
            batch = json.loads(messages[-1]['content'])
            groups.append(schema)
            attempt = usage_ledger.Attempt(endpoint='https://example.invalid', model='offline')
            attempt.start()
            attempt.finish()
            if schema is rt.POLISH_SCHEMA:
                assert 'source_head' in messages[0]['content']
            reply = []
            for line in batch.get('items', batch.get('lines')):
                if not line.get('translate', True):
                    continue
                ident = line['id']
                index = int(ident[1:])
                if schema is rt.REFLECT_SCHEMA:
                    reply.append(dict(id=ident, issues=['缩短']))
                else:
                    num = 201 + index
                    name = 'Bluehaven'
                    if schema is rt.POLISH_SCHEMA:
                        if index == 33:
                            num += 1
                        if index == 54:
                            name = 'Harbour'
                    text = f'{name} ship {num} ' + ('is here.' if schema is rt.POLISH_SCHEMA else 'has arrived.')
                    reply.append(dict(id=ident, source_head='蓝港的第', translation=text))
            return dict(items=reply)

    with usage_ledger.watched(limit=16) as ledger:
        result = st.translate(project, None, Table(), target='en', mode='refined', official_terms=False,
                              knowledge=False, glossary_pairs=[('蓝港', 'Bluehaven')], max_items=24, workers=2)
    assert len(ledger) == len(groups) == 11
    assert not result.failed and not result.pending
    assert len(result.translations) == n and len(result.refine.polished) == n-2
    assert result.refine.kept_literal['k33'] == 'number_mismatch'
    assert result.refine.kept_literal['k54'].startswith('terminology_mismatch')
    assert rt.POLISH_SCHEMA in groups and rt.REFLECT_SCHEMA in groups
    for i, (key, value) in enumerate(result.translations.items()):
        assert key == f'k{i}' and value.text.startswith(f'Bluehaven ship {201+i} ')
    from twobyteasr.projects.studio_project import load_project, save_project
    st.apply_translation_result(project, result)
    restored = load_project(save_project(project, tmp_path/'roundtrip.2byteproj'))
    assert {key: value['text'] for key, value in st.records_of(restored).items()} == {
        key: value.text for key, value in result.translations.items()
    }


def test_paid_polish_from_before_the_ownership_check_is_reused_in_place():
    result = st.TranslationResult(target='en', provider='test', model='test', requested=('a',))
    result.translations['a'] = st.TranslatedItem('a', 'A', '甲', 'source', 'context')
    batch = [('a', '甲', 'A')]
    label = st.TARGET_LABELS['en']
    review_key = rt.step_key(result, rt.reflect_messages(batch, label=label))
    legacy = rt.polish_messages(batch, {'a': ['短']}, label=label)
    # Freeze the previous task's request identity independently of the new schema.
    legacy[0]['content'] = (
        f'你是{label}字幕润色编辑。每条给出原文、直译稿和审校意见。按意见改写直译稿，'
        '让它准确、自然、口语化、适合当字幕读；保持原意、数字、专名和术语表里的译法，不增删信息，'
        '不加注释和引号，不出现时间码。只返回 JSON：{"items":[{"id":"…","translation":"…"}]}。')
    cache = {
        review_key: dict(ids=['a'], answer=dict(items=[dict(id='a', issues=['短'])])),
        rt.step_key(result, legacy): dict(ids=[], answer=dict(items=[dict(id='a', translation='First')])),
    }

    def sent(*_):
        pytest.fail('a paid answer was sent again')

    outcome = rt.refine_result(result, lambda: None, target='en', source_language='zh',
                               keys={'a': 'key'}, cache=cache, cancel_check=lambda: False, paid=sent)
    assert not outcome.problems and 'a' in outcome.polished
    assert result.translations['a'].text == 'First'
    assert not any(k.startswith(rt.STEP) for k in cache)


def test_sparse_second_review_neither_approves_missing_lines_nor_calls_polish_without_issues():
    # In the final twenty-row Japanese batch only the 7th and 16th
    # decisions were usable. Keep the other drafts outside the refined cache.
    keys = [f'line{i}' for i in range(20)]
    result = st.TranslationResult(target='zh-Hans', provider='offline', model='test', requested=tuple(keys))
    result.translations = {k: st.TranslatedItem(k, '出发', '出発', 'x', 'y') for k in keys}
    sent = []

    class Partial:
        def structured_complete(self, messages, schema, **kwargs):
            assert schema is rt.REFLECT_SCHEMA
            sent.append('全部 20 个 id' in messages[0]['content'])
            return {'items': [dict(id=keys[i], issues=[]) for i in (6, 15)]}

    cache = {}
    outcome = rt.refine_result(result, Partial, target='zh-Hans', source_language='ja',
                               keys=dict(zip(keys, keys)), cache=cache, cancel_check=lambda: False)
    assert sent == [True] and len(cache) == 2 and not outcome.problems
    assert len(outcome.kept_literal) == 18 and outcome.unchanged == [keys[6], keys[15]]
    assert all(item.text == '出发' for item in result.translations.values())
