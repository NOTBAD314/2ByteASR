"""听校的理由句在别的界面语言里整句都要翻译：句子里的「句尾」「句首」不能原样夹在英文、日文里。"""
import pytest

from twobyteasr import i18n
from twobyteasr.studio import listen_check_widgets as widgets
from twobyteasr.subtitle_rules import listen_candidates as lc


def item(code, where, word='啊'):
    return dict(id='x', kind='extra_tail', reason=dict(code=code, params=dict(word=word, where=where)))


@pytest.fixture
def language(monkeypatch):
    def use(name):
        monkeypatch.setattr(i18n, '_CURRENT_LANGUAGE_CACHE', name)
    return use


@pytest.mark.parametrize('code', ['not_heard', 'program_removed', 'weak_support', 'other_sentence', 'repeated_next'])
@pytest.mark.parametrize('where', ['tail', 'head', 'inside'])
def test_the_place_word_inside_a_reason_is_translated_with_the_sentence(language, code, where):
    place = lc._WHERE[where]
    language('zh')
    assert place in widgets.tr_reason(item(code, where))
    language('en')
    english = widgets.tr_reason(item(code, where))
    assert place not in english and i18n.translate(place, 'en') in english and '啊' in english
    assert not any('\u4e00' <= char <= '\u9fff' for char in english.replace('啊', '')), english
    language('ja')
    japanese = widgets.tr_reason(item(code, where))
    assert i18n.translate(place, 'ja') in japanese and (place == i18n.translate(place, 'ja') or place not in japanese)
    language('zh-Hant')
    assert i18n.translate(place, 'zh-Hant') in widgets.tr_reason(item(code, where))


def test_every_reason_and_kind_label_has_english_and_japanese_words():
    missing = []
    for name in ('en', 'ja'):
        table = i18n.language_table(name)
        for text in [*lc._REASONS.values(), *lc._LABELS.values(), *lc._WHERE.values(), '句中']:
            if text not in table:
                missing.append((name, text))
    assert missing == []
