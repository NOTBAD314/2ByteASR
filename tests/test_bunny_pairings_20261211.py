"""兔白 suggests which models go together (2026-12-11, user).

「讓兔白多建議些轉寫配合吧，比如主力轉寫建議用MOSS MAI2.5或Qwen3.1audio 字幕時間戳則根據語言有很多搭配等」.
What she says must be what the software does: the timeline model she names for a language is the one
the run really uses, and what is missing on this computer is said.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from twobyteasr.app import bunny_lookup, bunny_lore, bunny_pairings, bunny_persona, bunny_tips, bunny_troubleshoot
from twobyteasr.recognition.recognition_choices import ALIGNED_LANGUAGES, HostProfile, language_timeline

NVIDIA = HostProfile('win32', 'amd64', True, True, False, True)
PLAIN = HostProfile('win32', 'amd64', False, True, False, False)
MAC = HostProfile('darwin', 'arm64', False, True, True, True)
LANGUAGES = ('zh', *ALIGNED_LANGUAGES)


@pytest.mark.parametrize('language', LANGUAGES)
def test_the_timeline_she_names_is_the_one_the_run_uses(language):
    from twobyteasr.subtitle_rules.language_rules import supports
    for combo in bunny_pairings.combos(language):
        stage = language_timeline(combo.timeline, language, {})
        assert stage is None or not stage['rerouted'], (language, combo)
        if combo.timeline == 'haas_native':
            assert combo.primary == 'haas_ja' and language == 'ja'
        else:
            model = {'local': 'firered_aed'}.get(combo.timeline, combo.timeline)
            assert supports(model, 'align', language), (language, combo)


@pytest.mark.parametrize('language', LANGUAGES)
def test_moss_mai_and_qwen_audio_lead_for_every_language(language):
    rows = bunny_pairings.combos(language)
    assert {row.primary for row in rows[:3]} == {'moss', 'mai', 'qwen_audio'}
    assert len(rows) >= 3 and all(row.why for row in rows)


def test_chinese_and_japanese_have_their_own_timelines():
    assert {'local', 'qwen_aligner'} <= {row.timeline for row in bunny_pairings.combos('zh')}
    assert {'qwen_aligner', 'cohere_aligner', 'haas_native'} <= {row.timeline for row in bunny_pairings.combos('ja')}
    assert {row.timeline for row in bunny_pairings.combos('en')} == {'qwen_aligner'}


def test_the_models_and_services_are_the_ones_the_home_page_offers():
    from twobyteasr.app.ui import ASR_API_PRESETS, PRIMARY_MODEL_CHOICES, TIMELINE_MODEL_CHOICES
    primary = {value: required for _label, value, required in PRIMARY_MODEL_CHOICES}
    timeline = {value: required for _label, value, required in TIMELINE_MODEL_CHOICES}
    for key, model in bunny_pairings.PRIMARIES.items():
        if model.services:
            for service in model.services:
                assert model.model_id.casefold() in ASR_API_PRESETS[service]['model'].casefold(), (key, service)
        else:
            assert key in primary and (key == 'haas_ja' or set(model.files) <= primary[key])
    for key, model in bunny_pairings.TIMELINES.items():
        assert key in timeline and set(model.files) <= timeline[key]


def test_advice_for_a_computer_with_an_nvidia_card():
    text = bunny_pairings.advice({'subtitle_language': {'recognition_language': 'zh'}}, host=NVIDIA,
                                 installed={'moss', 'firered_aed'}, has_key=lambda service: False)
    assert '视频里说的话：中文' in text
    assert re.search(r'MOSS（本机）：已下载', text) and re.search(r'MAI 2\.5（云端）：没找到填好的 Key', text)
    assert re.search(r'Qwen3 对齐 · Ultra：还没下载', text)
    first = text.split('搭配（中文')[1].splitlines()[1]
    assert first.startswith('1. MOSS（本机） + FireRedASR2-AED') and '都准备好了' in first


def test_without_an_nvidia_card_the_ones_that_run_come_first():
    text = bunny_pairings.advice({'subtitle_language': {'recognition_language': 'zh'}}, host=PLAIN,
                                 installed={'qwen_ultra_aligner'}, has_key=lambda service: service == 'openrouter_word')
    assert re.search(r'MOSS（本机）：这台电脑不能用（需要 NVIDIA 显卡）', text)
    first = text.split('搭配（中文')[1].splitlines()[1]
    assert first.startswith('1. MAI 2.5（云端） + Qwen3 对齐 · Ultra') and '都准备好了' in first


def test_a_mac_is_not_told_to_use_windows_models():
    text = bunny_pairings.advice({'subtitle_language': {'recognition_language': 'ja'}}, host=MAC,
                                 installed={'mlx_qwen_aligner'}, has_key=lambda service: False)
    assert 'Qwen3 对齐（MLX）：已下载' in text and 'Ultra：' not in text
    rows = text.split('搭配（日语')[1].splitlines()
    assert 'Cohere' not in rows[1] and any('目前只能在 Windows 上运行' in row for row in rows if 'Cohere' in row)


def test_auto_language_shows_every_group_and_a_key_is_never_quoted(monkeypatch):
    from twobyteasr.providers import llm_config
    monkeypatch.setattr(llm_config, 'read_asr_api_key', lambda service, url='': ('sk-very-secret-value', 'store'))
    text = bunny_pairings.advice({'subtitle_language': {'recognition_language': 'auto'}}, host=NVIDIA, installed=set())
    assert '已填 Key' in text and 'secret' not in text
    assert all(f'搭配（{name}' in text for name in ('中文', '日语', '英语、韩语和欧洲语言'))
    assert len(text) < 2600


def test_she_can_look_it_up_and_does_so_by_herself(monkeypatch):
    from twobyteasr.app.bunny_tools import BACKGROUND, TOOLS
    assert 'pairings' in BACKGROUND and TOOLS['pairings'].background and 'pairings' in bunny_lookup.CHECKS
    monkeypatch.setattr(bunny_pairings, 'advice', lambda settings: '搭配表')
    assert bunny_lookup.run_check('pairings', settings={}) == '搭配表'
    assert '模型搭配' in bunny_persona.lookup_message('pairings', 'x')['content']
    prompt = bunny_persona.system_prompt(bunny_lore.feature_index())
    assert 'pairings' in prompt and 'MAI 2.5' in prompt and 'Qwen-Audio 3.1' in prompt


@pytest.mark.parametrize('question', [
    '主力转写用哪个模型好', '主力轉寫用哪個模型好', '日语视频怎么搭配模型', '字幕时间轴选哪个', '韓語影片時間軸用什麼',
    '模型怎么组合比较好', '推荐一下转写模型', '用什么模型识别最准'])
def test_a_question_about_models_is_looked_up_before_she_answers(question):
    assert bunny_persona.auto_lookup(question) == 'pairings'


@pytest.mark.parametrize('question, wanted', [
    ('识别失败了怎么回事', 'analyze_recognition'), ('我的电脑能不能用本机识别', 'hardware'),
    ('翻译用哪个模型', ''), ('这个动效怎么搭配颜色', ''), ('怎么组合两个片段', ''), ('你好', '')])
def test_other_questions_are_not_taken_over(question, wanted):
    assert bunny_persona.auto_lookup(question) == wanted


@pytest.mark.parametrize('question, wanted', [
    ('主力转写用什么好', 'trouble:mode:pairing_primary'),
    ('中文直播用哪个时间轴模型', 'trouble:mode:pairing_zh'),
    ('日语视频的模型怎么搭配', 'trouble:mode:pairing_ja'),
    ('韩语视频字幕时间轴选哪个', 'trouble:mode:pairing_other')])
def test_the_knowledge_base_finds_the_pairing(question, wanted):
    found = [entry.key for entry in bunny_lore.select_extra(question, bunny_lore.build_entries())]
    assert wanted in found[:3], found


def test_plan_names_are_the_ones_on_the_home_page():
    from twobyteasr.app.bunny_howto import HOWTO
    from twobyteasr.app.bunny_manual import MANUAL
    from twobyteasr.recognition.recognition_plans import plan_options
    entry = next(item for item in bunny_troubleshoot.TROUBLE if item.key == 'trouble:mode:which_plan')
    assert all(plan.label in entry.text and plan.label in MANUAL for plan in plan_options())
    said = MANUAL + ''.join(item.text for item in (*HOWTO, *bunny_troubleshoot.TROUBLE))
    assert '快速轻量' not in said                      # gone from the menu since 2026-10-22


def test_tips_name_the_recommended_models():
    text = '\n'.join(tip for where, tip in bunny_tips.TIPS if where == bunny_tips.HOME)
    assert all(name in text for name in ('MOSS', 'MAI 2.5', 'Qwen-Audio 3.1', 'FireRedASR2-AED', 'Qwen3 对齐'))


def test_a_wrong_language_is_not_sent_to_a_model_that_cannot_be_told_one():
    from twobyteasr.recognition.asr_capabilities import CLOUD, LOCAL
    assert LOCAL['moss'].manual_field is None
    for model in ('microsoft/mai-transcribe-2.5', 'qwen-audio-3.1-asr-flash-filetrans'):
        assert CLOUD[model].manual_field
    source = (Path(bunny_lore.__file__).parent/'bunny_report.py').read_text(encoding='utf-8')
    assert '能指定语言的（本机 MOSS' not in source and 'bunny_pairings.LANGUAGE_PRIMARIES' in source


def test_plain_chinese_questions_keep_their_words():
    """「什么」 was folded to 「什幺」 (么 is also 幺's 繁體), so no entry's 「怎么」 ever matched."""
    assert bunny_lore.to_hans('为什么怎么选什么模型') == '为什么怎么选什么模型'
    assert bunny_lore.to_hans('為什麼怎麼選什麼模型') == '为什么怎么选什么模型'


def test_a_key_is_looked_up_at_the_address_it_was_saved_with(monkeypatch):
    """Keys are kept per service and address: the service in use has its saved one, others their preset."""
    from twobyteasr.app.ui import ASR_API_PRESETS
    from twobyteasr.providers import llm_config
    asked = {}
    monkeypatch.setattr(llm_config, 'read_asr_api_key', lambda service, url='': (asked.setdefault(service, url), ('', ''))[1])
    mine = 'https://llm-1.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/asr/transcription'
    bunny_pairings.advice({'models': {'qwen_asr_api_provider': 'qwen31_filetrans', 'qwen_asr_api_url': mine}},
                          host=PLAIN, installed=set())
    assert asked['qwen31_filetrans'] == mine
    assert asked['openrouter_word'] == ASR_API_PRESETS['openrouter_word']['url']
    assert asked['mosi_moss_pro'] == ASR_API_PRESETS['mosi_moss_pro']['url']


def test_without_a_text_ai_she_still_answers_from_the_table():
    from twobyteasr.app.feature_search import entries
    features = entries(object())
    reply = bunny_persona.offline_reply('日语视频怎么搭配模型', features, {}, host=NVIDIA)
    assert '日语' in reply.lines[0] and 'MOSS（本机） + Qwen3 对齐 · Ultra' in reply.lines[0]
    assert any('Haas-ja-v1.0' in row for row in reply.detail) and reply.mood != 'sorry'
    assert reply.offer_open and reply.offer_open != 'text_ai'
    without = bunny_persona.offline_reply('中文视频主力转写用哪个', features, {}, host=PLAIN)
    assert '云端' in without.lines[0] and any('需要 NVIDIA 显卡' in row for row in without.detail)
    every = bunny_persona.offline_reply('主力轉寫用哪個模型好', features, {}, host=NVIDIA)
    assert {'中文', '日语', '英语'} <= {row.split('：')[0].split('、')[0].lstrip('· ') for row in every.detail}
    mine = {'subtitle_language': {'recognition_language': 'ko'}}
    assert '韩语' in bunny_persona.offline_reply('字幕时间轴选哪个', features, mine, host=NVIDIA).lines[0]
    for answer in (reply, without, every):
        assert len(answer.detail) <= bunny_persona.DETAIL_ROWS
        assert all(len(row) <= bunny_persona.DETAIL_ROW_CHARS for row in answer.detail)
        assert sum(map(len, answer.detail)) <= bunny_persona.DETAIL_CHARS
    assert bunny_persona.offline_reply('今天天气好吗', features).mood == 'sorry'
