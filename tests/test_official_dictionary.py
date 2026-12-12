"""Official dictionaries: zstd packs, read-only index, recall, guards, promotion (2026-12-09).

The game, names and lines below are invented for the tests; the fixtures under
tests/fixtures/official_dictionary were compressed with the real zstd library
from ``terms_jsonl()`` / ``frames_payload()`` so the pure decoder is checked
against genuine Huffman / FSE output.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / 'fixtures' / 'official_dictionary'
GAME = '星槎物语'


def terms_jsonl() -> bytes:
    rows = [
        {'id': 'c001', 'category': '角色', 'names': {'zh-Hans': {'云雀': 120, '云鹊': 3}, 'zh-Hant': '雲雀',
                                                     'ja': 'ヒバリ', 'en': 'Skylark'},
         'readings': {'ja': 'ひばり'}},
        {'id': 'c002', 'category': '角色', 'names': {'zh-Hans': '白露', 'ja': 'シラツユ', 'en': 'Hakuro'}},
        {'id': 'c003', 'category': '地点', 'names': {'zh-Hans': '琥珀港', 'ja': 'コハク港', 'en': 'Amber Harbor'}},
        {'id': 'c004', 'category': '物品', 'names': {'zh-Hans': '星砂', 'ja': 'ホシズナ', 'en': 'Stardust Sand'}},
        {'id': 'c005', 'category': '物品', 'names': {'ja': 'コハク鍵'},
         'translations': {'zh-Hans': [{'text': '琥珀钥匙', 'count': 40}, {'text': '琥珀之钥', 'count': 9}]}},
    ]
    for index in range(300):
        rows.append({'id': f'f{index:03d}', 'category': '道具',
                     'names': {'zh-Hans': f'灵石{index:03d}号', 'en': f'Spirit Stone No.{index}',
                               'ja': f'霊石{index:03d}'}})
    return ('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n').encode('utf-8')


def frames_payload() -> tuple[bytes, bytes]:
    first = b''.join(f'line {i}: {"abc" * (i % 7)} {i * i}\n'.encode() for i in range(2000))
    second = ('雲雀と白露の旅。' * 900).encode('utf-8') + bytes(range(256)) * 40
    return first, second


def make_bundle(path: Path, *, terms: bytes | None = None, zst: bool = True, bundle_id: str = 'xingcha') -> Path:
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('manifest.json', json.dumps({
            'format': 'gtd-bundle/1', 'id': bundle_id, 'title': GAME + ' 官方辞典',
            'game': {'id': 'xingcha', 'names': {'zh-Hans': GAME, 'en': 'Star Raft Tales'}},
            'version': '1.0', 'languages': ['zh_cn', 'ja_jp', 'en_us', 'zh_tw']}, ensure_ascii=False))
        if terms is None:
            archive.writestr('tables/terms_all.jsonl.zst', (FIXTURES / 'terms_all.jsonl.zst').read_bytes())
        else:
            archive.writestr('tables/terms_all.jsonl' + ('.zst' if zst else ''), terms)
        archive.writestr('tables/pronouns_ja.jsonl', '\n'.join([
            json.dumps({'id': 'p1', 'text': 'わらわ', 'count': 12}, ensure_ascii=False),
            json.dumps({'id': 'p2', 'text': 'それがし'}, ensure_ascii=False),
            'not json',
        ]))
        quest = [
            {'quest': 'q1', 'title': {'zh-Hans': '第一章 琥珀港', 'ja': '第一章 コハク港'}, 'order': 1,
             'speaker': {'zh-Hans': '云雀', 'ja': 'ヒバリ'}, 'text': {'zh-Hans': '我们到琥珀港了。', 'ja': 'コハク港に着いたよ。'}},
            {'quest': 'q1', 'order': 2, 'speaker': {'zh-Hans': '白露'},
             'text': {'zh-Hans': '先去找星砂吧。', 'ja': 'まず星砂を探そう。'}},
        ]
        archive.writestr('tables/quests_main.jsonl', '\n'.join(json.dumps(r, ensure_ascii=False) for r in quest))
    return path


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path / 'local'))
    from twobyteasr.glossary import official_dictionary as od
    od._CACHE.clear()
    return tmp_path


# ------------------------------------------------------------ zstd
def test_pure_decoder_reads_real_zstd_frames():
    from twobyteasr.glossary.zstd_decode import ZstdError, decompress_pure, is_zstd
    assert decompress_pure((FIXTURES / 'terms_all.jsonl.zst').read_bytes()) == terms_jsonl()
    first, second = frames_payload()
    blob = (FIXTURES / 'frames.zst').read_bytes()
    assert is_zstd(blob)
    assert decompress_pure(blob) == first + second       # checksum frame + skippable frame + level 19
    with pytest.raises(ZstdError):
        decompress_pure(b'not zstd at all')
    with pytest.raises(ZstdError):
        decompress_pure(blob[:len(blob) // 2])
    with pytest.raises(ZstdError):
        decompress_pure(blob, max_output=1000)


# ------------------------------------------------------------ bundle and index
def test_bundle_installs_as_read_only_index_with_counts(data_root):
    from twobyteasr.glossary import official_dictionary as od
    from twobyteasr.glossary.corpus_bundle import parse_bundle
    path = make_bundle(data_root / 'pack.zip')
    parsed = parse_bundle(path)
    assert parsed.manifest.bundle_id == 'xingcha' and GAME in parsed.manifest.game_names
    assert parsed.skipped_rows == 1                      # the 'not json' line
    result = od.install_bundle(path)
    assert not result.refused and result.info is not None
    info = od.get('xingcha')
    assert info.counts['concepts'] == 307 and info.counts['quests'] == 1 and info.counts['dialogue'] == 4
    assert set(info.languages) >= {'zh-Hans', 'zh-Hant', 'ja', 'en'}
    dictionary = od.OfficialDictionary.open(info)
    found = dictionary.search('云')
    assert found and found[0]['names']['zh-Hans'][0] == ('云雀', 120)      # most frequent form first
    assert [r['key'] for r in dictionary.search('珀港')] == ['c003']      # substring, not only prefix
    assert dictionary.search('spirit stone no.12')[0]['key'] == 'f012'
    assert dictionary.quests('zh-Hans')[0][:2] == ('q1', '第一章 琥珀港')
    assert [t for _s, _sp, t in dictionary.dialogue('q1', 'ja')] == ['コハク港に着いたよ。', 'まず星砂を探そう。']
    # the index is opened read-only
    import sqlite3
    with pytest.raises(sqlite3.OperationalError):
        dictionary._db().execute("DELETE FROM names")


def test_recall_returns_top_k_exact_and_phonetic_with_frequencies(data_root):
    from twobyteasr.glossary import official_dictionary as od
    od.install_bundle(make_bundle(data_root / 'pack.zip'))
    active = od.active([GAME])
    assert active and not od.active(['别的游戏'])
    hits = od.recall(['刚才云鹊说要去琥珀港买星砂'], source_lang='zh-Hans', dictionaries=active, k=5)
    keys = [h.key for h in hits]
    assert keys[:1] == ['c003'] and set(keys) >= {'c001', 'c003', 'c004'}
    skylark = next(h for h in hits if h.key == 'c001')
    assert skylark.forms('zh-Hans')[:2] == [('云雀', 120), ('云鹊', 3)]
    assert od.recall(['完全无关的句子'], source_lang='zh-Hans', dictionaries=active) == []
    # phonetic only: 「云却」 sounds like 云雀 / 云鹊 but is not written like it
    sound = od.recall(['他说云却会来'], source_lang='zh-Hans', dictionaries=active)
    assert [(h.key, h.kind) for h in sound] == [('c001', 'phonetic')]
    assert len(od.recall(['灵石001号 灵石002号 灵石003号 灵石004号'], source_lang='zh-Hans',
                         dictionaries=active, k=3)) == 3


def test_ai_hints_only_appear_when_a_bound_dictionary_hits(data_root):
    from twobyteasr.glossary import official_dictionary as od
    assert od.proofread_hints(['云却来了'], 'zh-Hans', game_names=[GAME]) == ''      # nothing installed
    od.install_bundle(make_bundle(data_root / 'pack.zip'))
    block = od.proofread_hints(['云却来了'], 'zh-Hans', game_names=[GAME])
    assert od.PROOFREAD_RULE in block and '「云却」' in block and '「云雀」' in block
    assert od.proofread_hints(['云却来了'], 'zh-Hans', game_names=['别的游戏']) == ''
    od.set_enabled('xingcha', False)
    assert od.proofread_hints(['云却来了'], 'zh-Hans', game_names=[GAME]) == ''
    od.set_enabled('xingcha', True)
    od.set_binding('xingcha', 'always')
    assert od.proofread_hints(['云却来了'], 'zh-Hans', game_names=[]) != ''
    recall = od.translation_recall('ja', 'zh-Hans', f'{GAME} 第一章')
    terms = recall.terms(['コハク鍵を拾った'])
    assert terms == [{'source': 'コハク鍵', 'translations': [{'text': '琥珀钥匙', 'count': 40},
                                                           {'text': '琥珀之钥', 'count': 9}], 'category': '物品'}]
    assert recall.identity.startswith('xingcha@')
    assert dict(od.top_hits('xingcha'))['c001'] >= 2      # used by the proofreading calls above


def test_translation_request_carries_dictionary_only_when_given():
    from twobyteasr.subtitle_rules import subtitle_translation as st
    from twobyteasr.glossary.official_dictionary import TRANSLATION_RULE
    batch = st.TranslationBatch(lines=(st.BatchLine(id='a', text='コハク鍵を拾った', speaker='', translate=True),))
    plain = st.build_messages(batch, target='zh-Hans', source_language='ja')
    assert st.build_messages(batch, target='zh-Hans', source_language='ja', official_terms=()) == plain
    rows = [{'source': 'コハク鍵', 'translations': [{'text': '琥珀钥匙', 'count': 40}]}]
    extended = st.build_messages(batch, target='zh-Hans', source_language='ja', official_terms=rows)
    assert TRANSLATION_RULE in extended[0]['content'] and TRANSLATION_RULE not in plain[0]['content']
    assert json.loads(extended[1]['content'])['official_dictionary'] == rows
    assert 'official_dictionary' not in json.loads(plain[1]['content'])


def test_degraded_pack_update_is_refused_unless_forced(data_root):
    from twobyteasr.glossary import official_dictionary as od
    od.install_bundle(make_bundle(data_root / 'pack.zip'))
    small = b'\n'.join(json.dumps({'id': f'c{i}', 'names': {'zh-Hans': n}}, ensure_ascii=False).encode()
                       for i, n in enumerate(['云雀', '白露', '琥珀港']))
    result = od.install_bundle(make_bundle(data_root / 'small.zip', terms=small, zst=False))
    assert result.refused and '拒绝覆盖' in result.message
    assert od.get('xingcha').counts['concepts'] == 307           # old copy untouched
    forced = od.install_bundle(make_bundle(data_root / 'small.zip', terms=small, zst=False), force=True)
    assert not forced.refused and od.get('xingcha').counts['concepts'] == 5     # 3 terms + 2 pronouns
    assert any('强制覆盖' in w for w in forced.warnings)


def test_promote_copies_concepts_into_the_user_glossary(data_root, monkeypatch):
    import subtitle_core as legacy
    from twobyteasr.glossary import multilingual_terms as m
    from twobyteasr.glossary import official_dictionary as od
    monkeypatch.setattr(legacy, 'LEARNED_TERMS_PATH', str(data_root / 'terms.json'))
    legacy.atomic_write_json(legacy.LEARNED_TERMS_PATH, {'schema': 2, 'games': {'xc': {
        'game': GAME, 'library_id': 'xc', 'mappings': []}}})
    od.install_bundle(make_bundle(data_root / 'pack.zip'))
    dictionary = od.OfficialDictionary.open(od.get('xingcha'))
    ids = dictionary.concept_ids_for_keys(['c001', 'c003'])
    od.promote(legacy, 'xc', dictionary, ids)
    concepts = m.read_concepts(legacy, 'xc')
    names = {c['names']['zh-Hans']['name']: c for c in concepts if 'zh-Hans' in c['names']}
    assert set(names) >= {'云雀', '琥珀港'}
    assert names['云雀']['names']['zh-Hans']['aliases'] == ['云鹊']
    assert names['云雀']['names']['ja']['name'] == 'ヒバリ'
    od.promote(legacy, 'xc', dictionary, ids)                      # repeat: same stable ids, no duplicates
    assert len([c for c in m.read_concepts(legacy, 'xc') if 'zh-Hans' in c['names']
                and c['names']['zh-Hans']['name'] == '云雀']) == 1


# ------------------------------------------------------------ guard and term sources
def test_guard_checks_alive_migration_counts_drift_and_empty_values():
    from twobyteasr.glossary.term_source_guard import GuardPolicy, SourceStats, evaluate
    policy = GuardPolicy(min_entries=100, min_hit_rate=0.05)
    good = SourceStats(entries=1000, empty=10, recognized=1200, total_keys=9000)
    assert evaluate(None, good, policy).accepted
    assert not evaluate(good, None, policy, unreachable='http_503').accepted
    assert '迁移' in evaluate(None, SourceStats(entries=1000, recognized=10, total_keys=9000), policy).message
    assert '下限' in evaluate(None, SourceStats(entries=50, recognized=60, total_keys=100), policy).message
    dropped = evaluate(good, SourceStats(entries=880, empty=8, recognized=1100, total_keys=9000), policy)
    assert not dropped.accepted and '拒绝覆盖' in dropped.message
    assert evaluate(good, SourceStats(entries=950, empty=9, recognized=1150, total_keys=9000), policy).accepted
    emptier = evaluate(good, SourceStats(entries=1000, empty=150, recognized=1200, total_keys=9000), policy)
    assert not emptier.accepted and '空值' in emptier.message


def _minecraft_payloads(scale: int = 1):
    base = {}
    for index in range(600 * scale):
        base[f'block.minecraft.test_block_{index}'] = f'测试方块{index}'
        base[f'menu.option_{index}'] = f'菜单{index}'
    ja = {k: v.replace('测试方块', 'テストブロック') for k, v in base.items()}
    en = {k: v.replace('测试方块', 'Test Block ') for k, v in base.items()}
    tw = {k: v.replace('测试方块', '測試方塊') for k, v in base.items()}
    return dict(version='1.99', tables={'zh_cn': base, 'ja_jp': ja, 'en_us': en, 'zh_tw': tw},
                urls={}, notes=[])


def test_minecraft_source_aligns_locales_and_refuses_a_shrunken_upstream(data_root, monkeypatch):
    from twobyteasr.glossary import official_dictionary as od
    from twobyteasr.glossary import term_sources as ts
    adapter = ts.MinecraftJavaSource()
    monkeypatch.setattr(adapter, 'fetch', lambda board, emit: _minecraft_payloads())
    run = ts.run_source(adapter, board=None)
    assert run.verdict.accepted and run.installed.info.counts['concepts'] == 600
    dictionary = od.OfficialDictionary.open(od.get('minecraft-java'))
    row = dictionary.search('测试方块7')[0]
    assert row['key'].startswith('block.minecraft.test_block_7')
    assert {lang for lang in row['names']} == {'zh-Hans', 'zh-Hant', 'ja', 'en'}
    rows = ts.to_multilingual_concepts('minecraft-java', run.snapshot)
    assert rows[0]['names']['ja']['name'].startswith('テストブロック')
    shrunk = _minecraft_payloads()
    shrunk['tables']['zh_cn'] = {k: v for i, (k, v) in enumerate(shrunk['tables']['zh_cn'].items()) if i % 3}
    monkeypatch.setattr(adapter, 'fetch', lambda board, emit: shrunk)
    refused = ts.run_source(adapter, board=None)
    assert not refused.verdict.accepted and refused.installed is None
    assert od.get('minecraft-java').counts['concepts'] == 600      # kept
    def down(board, emit):
        raise ValueError('http_503')
    monkeypatch.setattr(adapter, 'fetch', down)
    offline = ts.run_source(adapter, board=None)
    assert not offline.verdict.accepted and '上游不可用' in offline.message


def test_official_dialogue_feeds_the_script_match_source(data_root):
    from twobyteasr.glossary import official_dictionary as od
    from twobyteasr.glossary.official_dictionary_ui import dialogue_sources
    od.install_bundle(make_bundle(data_root / 'pack.zip'))
    sources = dialogue_sources('zh')
    assert [(d.info.id, q, lang) for d, q, _t, _c, lang in sources] == [('xingcha', 'q1', 'zh-Hans')]
    dictionary, quest, _title, count, lang = sources[0]
    assert count == 2 and [t for _s, _sp, t in dictionary.dialogue(quest, lang)] == ['我们到琥珀港了。', '先去找星砂吧。']
