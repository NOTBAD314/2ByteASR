"""同一個詞登記了兩種譯名、用備註區分時，譯文兩種都沒用到就要列入待確認；用了其中一種就通過。

例：Apple＝「苹果公司（仅公司名称）」「苹果（仅水果）」，譯成「我吃了一个水果」要提醒。沒有備註、分不出來的，維持不提醒。
"""
import json

import pytest

from tests.test_subtitle_translation import FakeProvider, make_project
from twobyteasr.glossary import multilingual_terms as concepts
from twobyteasr.glossary import translation_terms as terms
from twobyteasr.subtitle_rules import subtitle_translation as st

COMPANY = dict(source='Apple', target='苹果公司', context='仅公司名称')
FRUIT = dict(source='Apple', target='苹果', context='仅水果')
NEITHER = '我吃了一个水果'


def library(name, *rows):
    return dict(id=name, name=name, source_language='ja', target_language='zh-Hans', terms=[dict(row) for row in rows])


def policy(*libraries, **options):
    return dict(enabled=True, selected_ids=[value['id'] for value in libraries], libraries=list(libraries), **options)


def issues(value, translation, source='Apple'):
    return terms.validation_issues(source, translation, terms.relevant(value, 'ja', 'zh-Hans', source))


TWO_NAMES = {
    'one library': policy(library('names', COMPANY, FRUIT)),
    'two libraries': policy(library('firms', COMPANY), library('food', FRUIT)),
    'the same name twice': policy(library('firms', COMPANY), library('food', FRUIT), library('more food', FRUIT)),
}


@pytest.mark.parametrize('value', TWO_NAMES.values(), ids=TWO_NAMES)
def test_neither_name_is_held_back_and_either_name_passes(value):
    assert {row['target'] for row in issues(value, NEITHER)} == {'苹果公司', '苹果'}
    assert not issues(value, '我吃了一个苹果')
    assert not issues(value, '苹果公司发布了新品')


def test_another_way_of_writing_either_name_passes():
    value = policy(library('names', dict(COMPANY, target_aliases=['果厂']), FRUIT))
    assert not issues(value, '果厂发布了新品')
    assert issues(value, NEITHER)


UNDECIDED = {
    'no notes': [dict(COMPANY, context=''), dict(FRUIT, context='')],
    'one note is missing': [COMPANY, dict(FRUIT, context='')],
    'the notes are the same': [COMPANY, dict(FRUIT, context=' 仅公司名称 ')],
}


@pytest.mark.parametrize('rows', UNDECIDED.values(), ids=UNDECIDED)
def test_names_that_nothing_tells_apart_are_still_left_to_the_user(rows):
    for value in (policy(library('names', *rows)), policy(library('one', rows[0]), library('two', rows[1]))):
        assert not issues(value, NEITHER)
        assert all(row['conflict'] for row in terms.relevant(value, 'ja', 'zh-Hans', 'Apple'))


def test_the_library_the_user_put_first_still_decides():
    value = policy(library('firms', COMPANY), library('food', FRUIT), preferred_libraries={'apple': 'food'})
    assert [row['target'] for row in issues(value, NEITHER)] == ['苹果']
    assert not issues(value, '我吃了一个苹果')


def test_a_word_shared_with_another_term_is_not_judged_by_halves():
    planet = dict(source='Mercury', target='水星', context='行星')
    metal = dict(source='Mercury', target='水银', context='金属')
    singer = dict(source='Freddie', target='佛莱迪', aliases=['Mercury'], context='歌手')
    value = policy(library('names', planet, metal, singer))
    for translation in ('水星很热', '水银有毒', '佛莱迪在唱歌', '他在唱歌'):
        assert not issues(value, translation, 'Mercury')


def test_shared_library_entries_with_descriptions_are_checked():
    def entry(identity, name, description):
        return dict(id=identity, description=description, names={
            'ja': concepts.name_record('Apple', confirmed=True), 'zh-Hans': concepts.name_record(name, confirmed=True)})
    shared = dict(id='shared', name='shared', shared_concepts=True, terms=[],
                  concepts=[entry('a', '苹果公司', '仅公司名称'), entry('b', '苹果', '仅水果')])
    value = policy(shared)
    assert issues(value, NEITHER)
    assert not issues(value, '我吃了一个苹果') and not issues(value, '苹果公司发布了新品')


def project(value=TWO_NAMES['one library']):
    made = make_project(['Appleを食べた'])
    made.generation_metadata[terms.KEY] = value
    return made


def answering(*texts):
    return FakeProvider(lambda _body, number: {'items': [dict(id='c0', translation=texts[min(number, len(texts)) - 1])]})


def test_the_model_is_asked_again_and_told_to_choose():
    made, provider, cache = project(), answering(NEITHER, '我吃了一个苹果'), {}
    result = st.translate(made, None, provider, target='zh-Hans', cache=cache)
    assert result.translations['c0'].text == '我吃了一个苹果'
    assert len(provider.calls) == 2
    assert NEITHER not in [row['text'] for row in cache.values()]
    asked = json.loads(provider.calls[0]['messages'][-1]['content'])['required_terms_by_id']['c0']
    assert {row['target']: row['context'] for row in asked} == {'苹果公司': '仅公司名称', '苹果': '仅水果'}
    assert not any(row.get('conflict') for row in asked)      # "conflict" tells the model not to choose


def test_a_translation_that_never_uses_a_name_is_not_taken_over():
    made = project()
    result = st.translate(made, None, answering(NEITHER), target='zh-Hans')
    assert 'c0' not in result.translations
    assert result.failed['c0'].startswith('terminology_mismatch')


@pytest.mark.parametrize('text, status', [(NEITHER, st.NEEDS_UPDATE), ('我吃了一个苹果', st.DONE)])
def test_translations_made_before_are_listed_for_review(text, status):
    made = project({})
    st.apply_translation_result(made, st.translate(made, None, answering(text), target='zh-Hans'))
    assert st.statuses(made)['c0'] == st.DONE
    made.generation_metadata[terms.KEY] = TWO_NAMES['one library']
    assert st.statuses(made)['c0'] == status
    assert made.generation_metadata[st.RENDER_KEY]['c0'] == text
