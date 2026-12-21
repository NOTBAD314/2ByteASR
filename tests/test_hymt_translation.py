"""Hy-MT models through the model's own plain prompt (2026-12-20).

With the JSON prompt a real Hy-MT3 1.8B translated the read-only context lines as well: every batch
after the first came back valid and shifted by three captions.
"""
import json

import pytest

from twobyteasr.subtitle_rules import hymt_translation as hymt
from twobyteasr.subtitle_rules.subtitle_translation import SourceCue, TranslationSource, translate


class Model:
    """Answers the numbered prompt; ``answer(lines)`` may return something else than one row per line."""
    provider_id = 'custom'

    def __init__(self, model='Hy-MT3-7B-Q8_0', answer=None):
        self.model, self.prompts, self.options = model, [], []
        self.answer = answer or (lambda lines: [f'第{line.split("号")[0].lstrip("第")}句译文' for line in lines])

    def concurrent_client(self):
        return self

    def complete(self, messages, **options):
        assert [message['role'] for message in messages] == ['user'] and 'response_format' not in options
        prompt = messages[0]['content']
        self.prompts.append(prompt)
        self.options.append(options)
        rows = prompt.split('\n\n', 1)[1].split('\n')
        single = not rows[0].startswith('[1] ')
        lines = rows if single else [row.split('] ', 1)[1] for row in rows]
        out = self.answer(lines)
        return out if isinstance(out, str) else out[0] if single else '\n'.join(f'[{i}] {row}' for i, row in enumerate(out, 1))


def source(count, language='ja', text='第{}号です'):
    return TranslationSource(cues=tuple(SourceCue(f'c{i}', text.format(i), i * 2000, i * 2000 + 1800, '', '', i)
                                        for i in range(count)), records={}, references={}, language=language)


def test_every_caption_keeps_its_own_translation_across_batches():
    model = Model()
    result = translate(source(95), None, model, target='zh-Hans', workers=4, max_items=40, context_cues=3)
    assert {cue: item.text for cue, item in result.translations.items()} == {f'c{i}': f'第{i}句译文' for i in range(95)}
    assert len(model.prompts) == 5 and result.prompt_version == hymt.PROMPT_VERSION
    assert all(prompt.count('号です') <= hymt.MAX_ITEMS for prompt in model.prompts)      # no context lines


def test_a_line_the_model_left_out_is_asked_for_alone():
    model = Model(answer=lambda lines: [f'第{line[1:].split("号")[0]}句译文' for line in lines][:len(lines) - (len(lines) > 1)])
    result = translate(source(6), None, model, target='zh-Hans', max_items=40)
    assert len(result.translations) == 6 and result.translations['c5'].text == '第5句译文'
    assert len(model.prompts) == 2 and model.prompts[1].endswith('\n\n第5号です')


def test_names_go_along_and_other_instructions_do_not():
    model = Model(answer=lambda lines: ['优子说的' for _ in lines])
    result = translate(source(2, text='ゆっこが言った{}回'), None, model, target='zh-Hans', glossary_pairs=(('ゆっこ', '优子'),),
                       style_prompt='像海盗一样说话', game_context='某个游戏', mode='refined')
    assert model.prompts[0].startswith('参考下面的翻译：\nゆっこ 翻译成 优子\n将以下文本翻译为 简体中文')
    assert '海盗' not in model.prompts[0] and '某个游戏' not in model.prompts[0]
    assert result.mode == 'single'


def test_the_english_prompt_without_chinese_on_either_side():
    model = Model(answer=lambda lines: ['Hello there' for _ in lines])
    translate(source(1, text='こんにちは{}'), None, model, target='en')
    assert model.prompts[0].startswith('Translate the following text into English.')


@pytest.mark.parametrize('answer, count, expected', [
    ('[1] 一\n[2] 二', 2, {1: '一', 2: '二'}),
    ('好的：\n[1] 一\n还有半句\n\n[2] 二', 2, {1: '一 还有半句', 2: '二'}),
    ('【1】一\n［2］：二', 2, {1: '一', 2: '二'}),
    ('[1] 一\n[1] 二\n[2] 三', 2, {2: '三'}),           # which one is line 1 is unknown
    ('[1] 一\n[7] 多出来的', 2, {1: '一'}),
    ('[1] 只有一句', 1, {1: '只有一句'}), ('', 1, {}), ('没有编号', 3, {})])
def test_reading_the_answer(answer, count, expected):
    assert hymt.parse_lines(answer, count) == expected


@pytest.mark.parametrize('name, expected', [
    ('Hy-MT3-7B-Q8_0', True), ('tencent/Hunyuan-MT-7B', True), ('hy_mt3', True), ('HY MT3 1.8B', True),
    ('deepseek-chat', False), ('hunyuan-turbo', False), ('', False), (None, False)])
def test_which_models_are_hymt(name, expected):
    assert hymt.is_hymt(name) is expected


def test_other_models_keep_the_json_request():
    class Chat(Model):
        def structured_complete(self, messages, schema, **options):
            self.prompts.append(json.loads(messages[-1]['content']))
            return {'items': [{'id': i, 'translation': '今天天气真好'} for i in self.prompts[-1]['output_ids']]}
    model = Chat('qwen3-8b')
    result = translate(source(30, text='今日はいい天気ですね'), None, model, target='zh-Hans', max_items=40)
    assert len(result.translations) == 30 and len(model.prompts) == 1
