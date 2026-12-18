"""Isolated reproductions of typed numeric translation, with no cloud calls."""
import pytest
from twobyteasr.subtitle_rules import subtitle_translation as st
from tests.test_subtitle_translation import FakeProvider, make_project, run


@pytest.mark.parametrize("source,answer,target,language", [
    ("100億。","100亿。","zh-Hans","ja"),
    ("100億。","10000000000。","zh-Hans","ja"),
    ("１００億円。","100亿日元。","zh-Hans","ja"),
    ("100億。","100億。","zh-Hant","ja"),
    ("百億円です。","一百亿日元。","zh-Hans","ja"),
    ("12.5萬","125000","zh-Hant","zh"),
    ("1.5M","150万。","zh-Hans","en"),
    ("2K","两千","zh-Hans","en"),
    ("1億2500万","1.25亿","zh-Hans","ja"),
    ("-0.5","负0.5","zh-Hans","en"),
    ("1.25B","12.5亿","zh-Hans","en"),
    ("1.5 KB","1.5 KB","zh-Hans","en"),
    ("100億。","ten billion.","en","ja"),
    ("100億円。","10 billion yen.","en","ja"),
    ("$100","一百美元","zh-Hans","en"),
    ("-0.5","负零点五","zh-Hans","it"),
    ("0,125","0.125","zh-Hans","it"),
    ("La somme est de 1\u202f250 €","金额为1250欧元","zh-Hans","fr"),
    ("Version v1.3 is out.","v1.3 版本已经发布。","zh-Hans","en"),
    ("F1 FP3","F1 第三次自由练习赛","zh-Hans","en"),
])
def test_known_equivalent_numeric_translations_are_not_failures(source,answer,target,language):
    assert st.validate_translation(source,answer,target,language) is None


@pytest.mark.parametrize("source,answer,target,language", [
    ("100億。","100万。","zh-Hans","ja"),
    ("100億。","100。","zh-Hans","ja"),
    ("100億円。","100亿人民币。","zh-Hans","ja"),
    ("100億円。","10 billion dollars.","en","ja"),
    ("100億円。","20 billion yen.","en","ja"),
    ("$100","一百日元","zh-Hans","en"),
    ("$100","100块（原文一百美元）并另付200美元","zh-Hans","en"),
    ("1,250円","1250","zh-Hans","ja"),
    ("1.5M","1.5万。","zh-Hans","en"),
    ("100億","100亿，实际是200亿。","zh-Hans","ja"),
    ("0,125","125","zh-Hans","it"),
    ("-0.5","零点五","zh-Hans","it"),
    ("100%","完全命中，而且有1000%的概率","zh-Hans","en"),
])
def test_wrong_quantity_or_currency_is_never_saved(source,answer,target,language):
    assert st.validate_translation(source,answer,target,language) == 'number_mismatch'


def test_number_retry_is_owned_by_its_cue_and_bilingual_data_is_durable(tmp_path):
    from twobyteasr.projects.studio_project import load_project, save_project
    texts = ["その全てがテティスに記録されている。","100億。","次に12.5万もある。"]
    project = make_project(texts)
    bodies = []
    def answer(body, index):
        bodies.append(body)
        answers = {'c0':'这些全部记录于忒提斯。','c1':'100万。','c2':'还有十二点五万。'}
        if index != 1:
            answers['c1'] = '10000000000。'
        return {"items":[{"id":key,"translation":answers[key]} for key in body['output_ids']]}
    result = run(project,FakeProvider(answer),max_items=3)
    assert result.requests == 2 and not result.failed
    assert bodies[1]['output_ids'] == ['c1']
    assert bodies[1]['validation_repairs']['items'][0]['preserve_quantities'] == [
        {'kind':'number','value':'10000000000','count':1}]
    assert st.apply_translation_result(project, result)
    loaded = load_project(save_project(project,tmp_path/'双语.2byteproj'))
    assert [c.text for c in loaded.cues] == texts
    assert loaded.generation_metadata['translations']['c1'] == '10000000000。'
    assert loaded.generation_metadata['translations']['c0'] == '这些全部记录于忒提斯。'
    assert loaded.generation_metadata['translations']['c2'] == '还有十二点五万。'
    from PySide6.QtWidgets import QApplication
    from twobyteasr.caption_style.bilingual_layout import companion_id, project_display_cues
    app = QApplication.instance() or QApplication([])
    loaded.studio_state['bilingual'] = {'mode':'bilingual'}
    displayed = {cue.id: cue for cue in project_display_cues(loaded)}
    original, translated = displayed['c1'], displayed[companion_id('c1')]
    assert original.text.startswith('100億') and translated.text.startswith('10000000000')
    assert (original.start_ms, original.end_ms) == (translated.start_ms, translated.end_ms)
    assert app is not None


def test_legacy_traditional_scale_false_failure_recovers_without_provider(monkeypatch):
    project = make_project(['100億。'])
    with monkeypatch.context() as patch:
        patch.setattr(st,'VALIDATION_VERSION','translation-language-quantities-repair-v4')
        patch.setattr(st,'validate_translation',lambda *a,**k:'number_mismatch')
        failed = run(project,FakeProvider(lambda *_:{'items':[{'id':'c0','translation':'100亿。'}]}))
        assert failed.failed == {'c0':'number_mismatch'}
        st.apply_translation_result(project,failed)
    def forbidden(*_):
        pytest.fail('an equivalent retained translation must not make a second request')
    recovered = run(project,FakeProvider(forbidden),ids=['c0'])
    assert recovered.requests == 0
    assert recovered.translations['c0'].text == '100亿。'



def test_formula_token_numbers_are_not_mistaken_for_translated_amounts():
    from twobyteasr.subtitle_rules import math_text
    original = '計算式は $2+3$、価格は100億円です。'
    project = make_project([original])
    project.studio_state[math_text.STATE_KEY] = math_text.state_value(True)
    body_log = []
    def answer(body, index):
        body_log.append(body)
        row = next(row for row in body['lines'] if row['translate'])
        assert '$2+3$' not in row['text'] and '⟦F1⟧' in row['text']
        text = '式子是⟦F1⟧，价格为100亿元。' if index == 1 else '式子是⟦F1⟧，价格为100亿日元。'
        return {'items':[{'id':'c0','translation':text}]}
    result = run(project,FakeProvider(answer))
    assert not result.failed and result.requests == 2
    assert result.translations['c0'].text == '式子是$2+3$，价格为100亿日元。'
    facts = body_log[1]['validation_repairs']['items'][0]['preserve_quantities']
    assert facts == [{'kind':'currency:JPY','value':'10000000000','count':1}]



def test_incorrect_numeric_retranslation_does_not_replace_a_current_bilingual_line():
    project = make_project(['100億円。'])
    def provider(text):
        return FakeProvider(lambda *_:{'items':[{'id':'c0','translation':text}]})
    st.apply_translation_result(project,run(project,provider('100亿日元。')))
    result = run(project,provider('100亿元。'),ids=['c0'])
    assert result.failed == {'c0':'number_mismatch'}
    st.apply_translation_result(project,result)
    assert project.cues[0].text == '100億円。'
    assert project.generation_metadata['translations']['c0'] == '100亿日元。'
    assert st.records_of(project)['c0']['last_error'] == 'number_mismatch'
