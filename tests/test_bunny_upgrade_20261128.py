"""Tests for 2026-11-28 兔白 persona, 1.2.0 KB, dual style (lively/soft), and greeting fixes."""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


@pytest.fixture(autouse=True)
def isolated_bunny_state(tmp_path, monkeypatch):
    from twobyteasr.app import bunny_bond, bunny_memory, bunny_permissions, onboarding
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    prev = onboarding.load_state()
    bunny_memory.clear_chats()
    bunny_bond.clear()
    onboarding.save_state({bunny_permissions.KEY: dict(bunny_permissions.DEFAULTS)})
    yield
    bunny_memory.clear_chats()
    bunny_bond.clear()
    onboarding.save_state(prev)


def test_bunny_permissions_style_roundtrip_and_fallback():
    from twobyteasr.app import bunny_permissions, onboarding
    assert bunny_permissions.STYLES == ('lively', 'soft')
    assert bunny_permissions.DEFAULTS['style'] == 'lively'
    assert bunny_permissions.current_style() == 'lively'

    bunny_permissions.save({'style': 'soft'})
    assert bunny_permissions.load()['style'] == 'soft'
    assert bunny_permissions.current_style() == 'soft'

    # Passing an invalid style to save() leaves valid stored style untouched
    bunny_permissions.save({'style': 'unknown_style'})
    assert bunny_permissions.load()['style'] == 'soft'

    # Corrupted stored style falls back cleanly to 'lively' on load()
    onboarding.save_state({bunny_permissions.KEY: {'style': 'unknown_style'}})
    assert bunny_permissions.load()['style'] == 'lively'
    assert bunny_permissions.current_style() == 'lively'


def test_bunny_settings_ui_persists_style(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app import application_settings_ui, bunny_permissions

    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))

    dialog = application_settings_ui.ApplicationSettingsDialog(
        None, {}, tmp_path / 'projects', browse=lambda *a: None,
        clear_recent=lambda: None, reset_layout=lambda: None)
    try:
        labels = [dialog.navigation.item(i).text() for i in range(dialog.navigation.count())]
        dialog.navigation.setCurrentRow(labels.index('兔白权限'))
        app.processEvents()
        assert dialog.bunny_style.objectName() == 'bunnyStyleSetting'
        soft_index = dialog.bunny_style.findData('soft')
        assert soft_index >= 0
        dialog.bunny_style.setCurrentIndex(soft_index)
        dialog._save_bunny_permissions()
        assert bunny_permissions.load()['style'] == 'soft'
        assert bunny_permissions.current_style() == 'soft'

        lively_index = dialog.bunny_style.findData('lively')
        assert lively_index >= 0
        dialog.bunny_style.setCurrentIndex(lively_index)
        dialog._save_bunny_permissions()
        assert bunny_permissions.load()['style'] == 'lively'
    finally:
        dialog._input_baseline = dict(dialog._input_values())
        dialog.reject()
        dialog.deleteLater()


def test_bunny_persona_rules_and_dual_style_inner_block():
    from twobyteasr.app import bunny_persona
    assert '一次只讲一步' not in bunny_persona.RULES
    assert '小兔紙' not in bunny_persona.REAL_PERSON_ANSWER
    assert '小兔纸' in bunny_persona.REAL_PERSON_ANSWER
    assert 8 <= len(bunny_persona.MEMES) <= 16

    lively_block = bunny_persona.inner_block({'uneasy': 0, 'meme_ok': True, 'plot_ok': False, 'style': 'lively'})
    soft_block = bunny_persona.inner_block({'uneasy': 0, 'meme_ok': True, 'plot_ok': False, 'style': 'soft'})
    assert '活泼调皮' in lively_block
    assert '软萌乖巧' in soft_block

    # Full-width comma recovery after ] or } and Traditional Chinese UI control names
    malformed = '{"lines": ["哇！"], "suggest": ["下一句"]， "mood": "comfort"}'
    parsed = bunny_persona.parse_reply(malformed, [])
    assert parsed.structured and parsed.mood == 'comfort' and parsed.lines == ['哇！']

    sample = bunny_persona.BunnyReply(lines=['打開「畫面與編碼」或「说明 → 回报问题／导出诊断…」，別點「瞎編按鈕」'], detail=())
    assert bunny_persona.unknown_names(sample, '画面与编码 说明 回报问题／导出诊断') == ['瞎編按鈕']


def test_bunny_lore_hk_tw_terms_120_entries_and_scared_false_positives():
    from twobyteasr.app import bunny_lore

    hans = bunny_lore.to_hans('影片匯出0秒黑屏當機')
    assert '视频' in hans
    assert '导出' in hans

    entries = bunny_lore.build_entries()
    scared_keys = [e.key for e in bunny_lore.select('恐怖游戏五杀', entries)]
    assert 'self:scared' not in scared_keys

    kb_entries = bunny_lore.select('1.2.0 专名与方案 和 文稿粗剪 怎么用', entries)
    kb_text = '\n'.join(f'{e.key}:{e.title}\n{e.text}' for e in kb_entries)
    assert kb_entries
    assert ('专名' in kb_text) or ('粗剪' in kb_text)

    extra = bunny_lore.select_extra('视频导出0秒闪退怎么办', entries)
    assert extra

    cover_entries = bunny_lore.select('封面模板 抽帧 怎么换', entries)
    assert cover_entries


def test_bunny_bond_and_tips_follow_style():
    from twobyteasr.app import bunny_bond, bunny_permissions, bunny_tips

    bunny_permissions.save({'style': 'lively'})
    pair = bunny_bond.greeting()
    assert all('上次聊的兔白都还记得' not in line for line in pair)
    assert pair in bunny_bond.GREETINGS[0]
    opener, tip = bunny_tips.tip_lines()
    assert opener in bunny_tips.LIVELY_OPENERS
    assert len(tip) <= 60

    bunny_permissions.save({'style': 'soft'})
    soft_pair = bunny_bond.greeting()
    assert all('上次聊的兔白都还记得' not in line for line in soft_pair)
    assert soft_pair in bunny_bond.SOFT_GREETINGS[0]
    soft_opener, soft_tip = bunny_tips.tip_lines()
    assert soft_opener in bunny_tips.SOFT_OPENERS
    assert len(soft_tip) <= 60


def test_bunny_chat_poke_pools_and_greeting_persistence(monkeypatch):
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.app import bunny_chat, bunny_memory, bunny_permissions

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(bunny_chat.BunnyChat, 'FLOATING', False)
    window = QWidget()
    chat = bunny_chat.BunnyChat(window)
    try:
        assert all('字幕' not in text for text, _mood in bunny_chat.POKE_LINES)
        assert set(bunny_chat.POKE_LINES) == set(bunny_chat.SOFT_POKE_LINES) | set(bunny_chat.LIVELY_POKE_LINES)

        orig_share = bunny_chat.POKE_TIP_SHARE
        bunny_chat.POKE_TIP_SHARE = 0.0
        try:
            bunny_permissions.save({'style': 'soft'})
            chat._pokes.clear()
            chat.reveal_all()
            chat.poke()
            chat.reveal_all()
            soft_texts = {t for t, _ in bunny_chat.SOFT_POKE_LINES}
            assert any(row[1] in soft_texts for row in chat.transcript)

            chat.transcript.clear()
            bunny_permissions.save({'style': 'lively'})
            chat._pokes.clear()
            chat.reveal_all()
            chat.poke()
            chat.reveal_all()
            lively_texts = {t for t, _ in bunny_chat.LIVELY_POKE_LINES}
            assert any(row[1] in lively_texts for row in chat.transcript)
        finally:
            bunny_chat.POKE_TIP_SHARE = orig_share

        # Restoring saved chat greets locally without duplicating "上次聊的兔白都还记得" to disk
        bunny_memory.save_chat('home', [('user', '你好'), ('bunny', '嗨～')])
        chat._restore_chat('home')
        chat._greeted = False
        chat._greet()
        chat._greeted = False
        chat._greet()
        all_text = '\n'.join(str(row[1]) for row in chat.transcript)
        assert '上次聊的兔白都还记得' not in all_text
        chat._save_chat()
        assert bunny_memory.load_chat('home') == [('user', '你好'), ('bunny', '嗨～')]
    finally:
        chat.close_chat()
        window.close()
        window.deleteLater()
        app.processEvents()


def test_touch_errands_and_scene_pools_have_ten_plus_unique_lines_per_style():
    from twobyteasr.app import bunny_errands, bunny_permissions, bunny_scenes, bunny_touch

    for mod_name, pools in (
        ('bunny_touch', bunny_touch.TOUCH_POOLS),
        ('bunny_errands', bunny_errands.ERRAND_POOLS),
        ('bunny_scenes', bunny_scenes.SCENE_POOLS),
    ):
        assert pools
        for key, (lively, soft) in pools.items():
            assert len(lively) >= 10, f'{mod_name}.{key} lively < 10'
            assert len(soft) >= 10, f'{mod_name}.{key} soft < 10'
            assert len(set(lively)) == len(lively), f'{mod_name}.{key} lively duplicates'
            assert len(set(soft)) == len(soft), f'{mod_name}.{key} soft duplicates'
            assert all(isinstance(s, str) and s.strip() for s in (*lively, *soft)), f'{mod_name}.{key} empty'

    # Anti-repeat & style isolation on BunnyTouch._pick, BunnyErrands._pick, and SceneErrands._scene_pick
    touch = bunny_touch.BunnyTouch.__new__(bunny_touch.BunnyTouch)
    errand = bunny_errands.BunnyErrands.__new__(bunny_errands.BunnyErrands)
    scene = bunny_scenes.SceneErrands.__new__(bunny_scenes.SceneErrands)
    for style, idx in (('lively', 0), ('soft', 1)):
        bunny_permissions.save({'style': style})
        touch_seen = [touch._from_pool('shake') for _ in range(5)]
        assert len(set(touch_seen)) == 5
        assert set(touch_seen) <= set(bunny_touch.TOUCH_POOLS['shake'][idx])

        errand_seen = [errand._from_pool('pounce_caught') for _ in range(5)]
        assert len(set(errand_seen)) == 5
        assert set(errand_seen) <= set(bunny_errands.ERRAND_POOLS['pounce_caught'][idx])

        scene_seen = [scene._scene_pick('ride_bar') for _ in range(5)]
        assert len(set(scene_seen)) == 5
        assert set(scene_seen) <= set(bunny_scenes.SCENE_POOLS['ride_bar'][idx])


def test_no_forced_memes_or_chuanzi_phrases():
    from twobyteasr.app import (
        bunny_bond, bunny_chat, bunny_errands, bunny_events, bunny_lore,
        bunny_manual, bunny_permissions, bunny_persona, bunny_scenes,
        bunny_tips, bunny_touch, bunny_troubleshoot,
    )

    banned = (
        '魔丸', '以下犯上', '倒反天罡', '真的很帅', '串子', '何意味',
        '这一块', '不烧心', '大绷住', '外耗', '邪修', '神人', '不是哥们',
        '那咋了', '已老实', '从从容容', '低山臭水', '还有高手', '回答我',
        '基础不基础', '这很幽默', '我真得控制你', '爱你老己', '轻松绷住', '感觉不如',
    )

    texts = [
        bunny_persona.PERSONA,
        *(f'{w}:{u}' for w, u in bunny_persona.MEMES),
        *(f'{e.title}\n{e.text}\n{" ".join(e.keywords)}' for e in bunny_lore.SELF),
        *bunny_permissions.STYLE_LABELS.values(),
        *(line for pair in bunny_touch.TOUCH_POOLS.values() for pool in pair for line in pool),
        *(line for pair in bunny_errands.ERRAND_POOLS.values() for pool in pair for line in pool),
        *(line for pair in bunny_scenes.SCENE_POOLS.values() for pool in pair for line in pool),
        *(line for line, _mood in bunny_chat.POKE_LINES),
        *(line for tier in (*bunny_bond.GREETINGS, *bunny_bond.SOFT_GREETINGS) for pair in tier for line in pair),
        *bunny_bond.LEVEL_UP,
        *bunny_bond.SOFT_LEVEL_UP,
        *(line for hint in bunny_events.HINTS.values() for line in hint.lines),
        *(line for _where, line in bunny_tips.TIPS),
        *bunny_tips.OPENERS,
        bunny_manual.MANUAL,
        *(f'{e.title}\n{e.text}\n{" ".join(e.keywords)}' for e in bunny_troubleshoot.entries()),
    ]
    joined = '\n'.join(texts)
    found = [word for word in banned if word in joined]
    assert not found, f'Still found forced/chuanzi words: {found}'

    cringe_banned = (
        '人家', '快哄我', '生气气', '贴贴', '全世界只有', '好坏',
        '讨厌啦', '害羞死了', '融化', '最喜欢的小兔纸', '蹭蹭手心',
        '搭在小兔纸手心里', '坏心眼', '赏半口',
    )
    lively_texts = [
        bunny_persona.PERSONA,
        *(f'{w}:{u}' for w, u in bunny_persona.MEMES),
        *(f'{e.title}\n{e.text}\n{" ".join(e.keywords)}' for e in bunny_lore.SELF),
        *bunny_permissions.STYLE_LABELS.values(),
        *(line for lively, _soft in bunny_touch.TOUCH_POOLS.values() for line in lively),
        *(line for lively, _soft in bunny_errands.ERRAND_POOLS.values() for line in lively),
        *(line for lively, _soft in bunny_scenes.SCENE_POOLS.values() for line in lively),
        *(line for line, _mood in bunny_chat.LIVELY_POKE_LINES),
        *(line for tier in bunny_bond.GREETINGS for pair in tier for line in pair),
        *bunny_bond.LEVEL_UP,
        *(line for hint in bunny_events.HINTS.values() for line in hint.lines),
        *bunny_tips.LIVELY_OPENERS,
        bunny_manual.MANUAL,
        *(f'{e.title}\n{e.text}\n{" ".join(e.keywords)}' for e in bunny_troubleshoot.entries()),
    ]
    cringe_joined = '\n'.join(lively_texts)
    cringe_found = [word for word in cringe_banned if word in cringe_joined]
    assert not cringe_found, f'Still found girlfriend-cringe words in lively/cat pools: {cringe_found}'

    awkward_banned = (
        '猫系', '小猫', '像猫', '抓过猫', '甩头躲开', '眯着眼睛',
        '鼓起腮帮子警告', '举起爪子', '盘腿一坐', '伸个懒腰', '打个哈欠',
    )
    awkward_found = [word for word in awkward_banned if word in cringe_joined]
    assert not awkward_found, f'Still found cat-mentions/stage-directions/lazy lines: {awkward_found}'

    valid_moods = set(bunny_persona.MOODS)
    bad_moods = [(line, mood) for line, mood in bunny_chat.POKE_LINES if mood not in valid_moods]
    assert not bad_moods, f'Invalid poke moods: {bad_moods}'


