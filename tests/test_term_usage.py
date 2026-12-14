"""What the 词库 window says about these captions (2026-12-12)."""
from twobyteasr.glossary import multilingual_terms as m, term_usage as usage, translation_terms as t
from tests.test_multilingual_terms import store    # noqa: F401 - fixture: an isolated personal glossary


def _library(store, name, rows, source='ja', target='zh-Hans'):
    identity = store.create_learned_content(name)
    for source_name, target_name in rows:
        row = m.concept(source_name, source)
        if target_name:
            row['names'][target] = m.name_record(target_name)
        m.save_concept(store, identity, row)
    return identity


LINES = [('c1', '長離さん引けたのが一番うれしい'), ('c2', 'ブラント強すぎない？ブラント欲しい'), ('c3', 'ローバーって呼ばれる'),
         ('c4', '今日はカルロッタの話、カルロッタ最高'), ('c5', 'ゲームのコメント、ゲーム楽しい'), ('c6', '黒海岸')]


def _scan(store, lines=LINES, source='ja', target='zh-Hans'):
    return usage.scan(store, store.glossary_catalog(), lines, source, target)


def test_counts_marks_and_missing_names_per_library(store):
    first = _library(store, '鳴潮', [('長離', '长离'), ('ブラント', ''), ('ローバー', '漂泊者'), ('音骸', '声骸')])
    second = _library(store, '节目', [('ローバー', 'Rover')])
    result = _scan(store)
    rows = {row.id: row for row in result.libraries}
    assert (rows[first].total, rows[first].usable) == (4, 3)
    assert [(w.source, w.target, w.count) for w in rows[first].words] == [('ブラント', '', 2), ('ローバー', '漂泊者', 1), ('長離', '长离', 1)]
    assert [(w.source, w.target) for w in rows[second].words] == [('ローバー', 'Rover')]
    assert {w.target for w in result.words[t.match_text('ローバー')]} == {'漂泊者', 'Rover'}
    for cue_id, text in LINES:
        for start, end, surface in result.marks.get(cue_id, ()):
            assert t.match_text(text[start:end]) == surface
    assert 'c6' not in result.marks


def test_what_is_shown_is_what_the_translation_uses(store):
    """The same words, name by name, as the rules a translation request carries."""
    identity = _library(store, '鳴潮', [('長離', '长离'), ('ブラント', ''), ('Ann', '安'), ('黒海岸', '黑海岸')])
    policy = m.hydrate_policy(dict(enabled=True, concept_library_ids=[identity]), store)
    lines = [*LINES, ('c7', 'Anna と Ann'), ('c8', '黒 海 岸')]
    result = _scan(store, lines)
    shown = {w.source for group in result.words.values() for w in group if w.target}
    sent = {row['source'] for _cue, text in lines for row in t.relevant(policy, 'ja', 'zh-Hans', text)}
    assert shown == sent == {'長離', 'Ann', '黒海岸'}
    assert len(result.marks['c7']) == 1


def test_marks_stay_on_the_word_when_folding_changes_the_length(store):
    _library(store, '鳴潮', [('ガラテア', '伽拉忒亚')])
    text = '㌔と ガラテア です'
    start, end, _surface = _scan(store, [('c', text)]).marks['c'][0]
    assert text[start:end] == 'ガラテア'


def test_an_unspecified_chinese_name_shows_as_missing_until_it_is_translated(store):
    """Proofreading libraries hold names without a language; a translation never used them."""
    result = usage.scan(store, store.glossary_catalog(), [('c', '艾莉娅来了')], 'zh', 'en')
    word = result.words[t.match_text('艾莉娅')][0]
    assert word.target == ''
    _id, undo = usage.add_name(store, 'test', 'zh', '艾莉娅', 'en', 'Aria')
    policy = m.hydrate_policy(dict(enabled=True, concept_library_ids=['test']), store)
    assert t.relevant(policy, 'zh', 'en', '艾莉娅来了')[0]['target'] == 'Aria'
    row = m.read_concepts(store, 'test')[0]
    assert row['names']['zh-Hans']['mishearings'] == ['艾丽呀']       # proofreading keeps its wrong spellings
    undo()
    assert not t.relevant(m.hydrate_policy(dict(enabled=True, concept_library_ids=['test']), store), 'zh', 'en', '艾莉娅来了')


def test_suggestions_are_repeated_names_no_library_has(store):
    _library(store, '鳴潮', [('ブラント', '')])
    rows = usage.suggest(_scan(store), LINES)
    assert [(row.source, row.count) for row in rows] == [('カルロッタ', 2)]        # not ゲーム, not the known ブラント
    _library(store, '节目', [('カルロッタ先生', '珂莱塔老师')])
    inside = [('a', 'カルロッタ先生です'), ('b', 'カルロッタ先生だよ')]
    assert usage.suggest(_scan(store, inside), inside) == []                       # a piece of a known name
    english = [('a', 'I met Verina today.'), ('b', 'Then Verina left. Today was fun'), ('c', 'Today was long')]
    assert [row.source for row in usage.suggest(_scan(store, english, 'en'), english)] == ['Verina']


def test_an_official_dictionary_suggests_its_own_translation(store, monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.glossary import official_dictionary as od
    hit = od.Hit('game', 1, 'k', '角色', 'カルロッタ', 'カルロッタ', 'ja', 'exact', {'zh-Hans': [('珂莱塔', 9), ('卡洛塔', 1)]})
    other = od.Hit('game', 2, 'k2', '地点', '黒海岸', '黒海岸', 'zh-Hant', 'exact', {'zh-Hans': [('黑海岸', 3)]})
    monkeypatch.setattr(od, 'translation_recall', lambda *a, **k: SimpleNamespace(source_lang='ja', target_lang='zh-Hans', dictionaries=[1]))
    monkeypatch.setattr(od, 'recall', lambda texts, **k: [h for h in (hit, other) if any(h.matched in text for text in texts)])
    rows = usage.suggest(_scan(store), LINES)
    assert [(row.source, row.target, row.origin, row.count) for row in rows] == [
        ('カルロッタ', '珂莱塔', 'official', 2), ('ブラント', '', 'repeated', 2)]


def test_adding_a_name_and_taking_it_back(store):
    identity = _library(store, '鳴潮', [('ブラント', '')])
    before = m.read_concepts(store, identity)
    _id, undo_missing = usage.add_name(store, identity, 'ja', 'ブラント', 'zh-Hans', '布兰特')
    _id, undo_new = usage.add_name(store, identity, 'ja', 'カルロッタ', 'zh-Hans', '珂莱塔')
    policy = m.hydrate_policy(dict(enabled=True, concept_library_ids=[identity]), store)
    assert {row['target'] for _c, text in LINES for row in t.relevant(policy, 'ja', 'zh-Hans', text)} == {'布兰特', '珂莱塔'}
    assert len(m.read_concepts(store, identity)) == 2
    undo_new(); undo_missing()
    assert m.read_concepts(store, identity) == before


def test_a_cancelled_scan_stops(store):
    _library(store, '鳴潮', [('長離', '长离')])
    assert usage.scan(store, store.glossary_catalog(), LINES, 'ja', 'zh-Hans', cancelled=lambda: True) is None
