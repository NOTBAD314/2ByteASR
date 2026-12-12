"""Living knowledge base: profiles, binding, AI injection, extraction, diff and write-back (2026-12-09)."""
from __future__ import annotations

import json

import pytest

from twobyteasr.glossary import knowledge_base as kb


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path / 'local'))
    kb._LOADED.clear()
    return tmp_path


def make_streamer():
    profile = kb.create('streamer', '小云', summary='常玩星槎物语的主播，说话快，爱用叠词。')
    text = profile.path.read_text('utf-8').replace('aliases', 'aliases')
    text = text.replace('always: false\n', 'aliases: 云云, Xiaoyun\nmatch: 小云直播\nalways: false\n')
    text = text.replace('## 名称\n', '## 名称\n- 阿白 — 小云的猫\n').replace('## 梗与口头禅\n', '## 梗与口头禅\n- 上大分：赢了\n')
    return kb.save(profile, text)


def test_profile_file_round_trip_and_sections(data_root):
    profile = make_streamer()
    assert profile.path.parent.name == 'streamer' and profile.path.suffix == '.md'
    again = kb.load(profile.path)
    assert again.kind == 'streamer' and again.name == '小云'
    assert again.aliases == ('云云', 'Xiaoyun') and again.match == ('小云直播',) and not again.always
    assert again.summary() == '常玩星槎物语的主播，说话快，爱用叠词。'
    assert again.items(kb.NAMES) == [('阿白', '小云的猫')]
    assert again.items(kb.MEMES) == [('上大分', '赢了')]
    general = kb.create('general', '通用规则')
    assert general.always                                  # 通用 binds to every task by default
    assert [p.name for p in kb.load_all()] == ['小云', '通用规则']


def test_binding_and_background_block(data_root):
    make_streamer()
    project = kb.create('project', '星槎物语', summary='一款航海冒险游戏。')
    assert kb.background_block(['别的游戏', 'D:/录播/2026-12-01']) == ''          # nothing matches
    block = kb.background_block(['星槎物语', 'D:/录播/【小云直播】第三章'])
    assert block.startswith('\n' + kb.KNOWLEDGE_RULE)
    assert '主播「小云」' in block and '阿白（小云的猫）' in block and '上大分（赢了）' in block
    assert block.index('主播「小云」') < block.index('游戏或项目「星槎物语」')
    assert len(kb.background_block(['星槎物语', '小云直播'], budget=200)) < 200 + len(kb.KNOWLEDGE_RULE) + 4
    assert [p.name for p in kb.bound_profiles(['xiaoyun 的录像'])] == ['小云']          # alias, case-insensitive
    kb.delete(project)
    assert '游戏或项目「星槎物语」' not in kb.background_block(['星槎物语', '小云直播'])


def test_proofreading_and_translation_requests_carry_the_block_only_when_bound(data_root, monkeypatch):
    from twobyteasr.subtitle_rules import subtitle_translation as st
    batch = st.TranslationBatch(lines=(st.BatchLine(id='a', text='阿白又上大分了', speaker='', translate=True),))
    plain = st.build_messages(batch, target='en', source_language='zh')
    assert st.build_messages(batch, target='en', source_language='zh', knowledge='') == plain
    make_streamer()
    block = kb.background_block(['小云直播'])
    with_kb = st.build_messages(batch, target='en', source_language='zh', knowledge=block)
    assert block in with_kb[0]['content'] and kb.KNOWLEDGE_RULE not in plain[0]['content']
    assert with_kb[1:] == plain[1:]
    assert kb.block_identity(block) and kb.block_identity('') == ''


class _Provider:
    def __init__(self, items, *, no_search=False):
        self.items, self.no_search, self.calls = items, no_search, []

    def structured_complete(self, messages, schema, **kwargs):
        from twobyteasr.providers.ai_providers import AIProviderError
        self.calls.append((messages, kwargs))
        if self.no_search and kwargs.get('enable_search'):
            raise AIProviderError('no search', category='unsupported_search')
        return {'items': self.items}


def test_extraction_skips_known_terms_and_falls_back_without_search(data_root):
    profile = make_streamer()
    items = [
        {'kind': 'name', 'term': '阿白', 'note': '猫', 'evidence': '阿白来了', 'verified': 'unknown', 'source': ''},
        {'kind': 'name', 'term': '琥珀港', 'note': '游戏里的港口', 'evidence': '我们到琥珀港了', 'verified': 'yes',
         'source': 'wiki.example'},
        {'kind': 'meme', 'term': '摸鱼王', 'note': '弹幕给小云起的外号', 'evidence': '摸鱼王又来了', 'verified': 'no',
         'source': ''},
        {'kind': 'meme', 'term': '琥珀港', 'note': '重复', 'evidence': '', 'verified': 'unknown', 'source': ''},
    ]
    provider = _Provider(items, no_search=True)
    proposals, note = kb.extract(provider, profile, ['阿白来了', '我们到琥珀港了', '摸鱼王又来了'], verify_online=True)
    assert [p.term for p in proposals] == ['琥珀港', '摸鱼王']
    assert [p.accepted for p in proposals] == [True, False]            # 核验不符 starts unticked
    assert '不支持联网核验' in note and len(provider.calls) == 2
    sent = json.loads(provider.calls[-1][0][1]['content'])
    assert '阿白' in sent['profile']['known_terms'] and sent['subtitles'][0] == '阿白来了'


def test_apply_diff_and_incremental_write_back(data_root):
    profile = make_streamer()
    proposals = [kb.Proposal('name', '琥珀港', '游戏里的港口', verified='yes', source='wiki.example'),
                 kb.Proposal('meme', '摸鱼王', '外号'), kb.Proposal('note', '周三不播', ''),
                 kb.Proposal('name', '阿白', '重复，不写')]
    before = profile.path.read_text('utf-8')
    after = kb.apply(before, proposals)
    change = kb.diff(before, after, profile.path.name)
    assert '+- 琥珀港 — 游戏里的港口（已联网核验：wiki.example）' in change
    assert '+- 摸鱼王 — 外号' in change and '+- 周三不播' in change and '阿白 — 重复' not in change
    names = kb.parse(after, profile.path).items(kb.NAMES)
    assert names == [('阿白', '小云的猫'), ('琥珀港', '游戏里的港口（已联网核验：wiki.example）')]
    # Someone edited the file meanwhile: write_back merges into what is on disk now.
    edited = before.replace('## 备注\n', '## 备注\n- 用户刚加的一行\n')
    profile.path.write_text(edited, 'utf-8')
    written, change = kb.write_back(profile, proposals)
    text = written.path.read_text('utf-8')
    assert '- 用户刚加的一行' in text and '- 琥珀港 — ' in text and text.count('- 阿白') == 1
    assert written.items(kb.NOTES) == [('用户刚加的一行', ''), ('周三不播', '')]
    again, nothing = kb.write_back(written, proposals)
    assert nothing == '' and again.path.read_text('utf-8') == text          # repeat writes nothing
