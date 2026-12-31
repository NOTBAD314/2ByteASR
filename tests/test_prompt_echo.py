"""Qwen's own instructions never become a caption, and nothing that was really said goes missing for it."""
import hashlib
import json
from pathlib import Path
import runpy
import sys
import types

import numpy as np
import pytest

from twobyteasr.glossary import adaptive_delivery
from twobyteasr.recognition import asr
from twobyteasr.recognition.prompt_echo import kind, only_prompt, second_is_better, without_prompt

NAMES = ['亚瑟', '安琪拉', '妲己', '后羿', '李白', '韩信', '赵云', 'Uzi']


@pytest.fixture
def context(monkeypatch):
    """The prompt exactly as the product builds it, with names, readings and the personal names of the local model."""
    from twobyteasr.glossary import terminology
    monkeypatch.setattr(terminology, 'runtime_snapshot', lambda: None)
    monkeypatch.setattr(terminology, 'recognition_hotwords', lambda _s: NAMES)
    monkeypatch.setattr(terminology, 'recognition_hotword_readings', lambda _s, _t: {'鎖暝': ['サメイ'], '白露': ['シラツユ']})
    base = asr.build_qwen_asr_context('D:/录像/20261224 周四直播录像.mp4')
    policy = types.SimpleNamespace(words=['兔白', '二字节', '小狐狸', '阿布', '洛克', '开门大吉'], valid=lambda: True)
    monkeypatch.setattr(adaptive_delivery, 'current', lambda *_: policy)
    full = adaptive_delivery.local_context(None, base, 192)
    assert full != base and '亚瑟、安琪拉' in full and 'サメイ' in full
    return full


def test_every_part_of_the_real_prompt_is_recognised(context):
    assert kind(context, context) == kind(asr.clean_subtitle_text(context), context) == 'prompt' and only_prompt(context, context)
    for piece in ('请忠实转写实际语音', '场景和词库只用于理解专名', '不要凭文件名或比赛知识补写未说内容',
                  '仅在实际语音提到时采用，保持大小写和数字', '听到这些读音时写成等号左边的写法', '仅供参考的专名写法，未听到时不要补写',
                  '亚瑟、安琪拉、妲己、后羿、李白、韩信', '兔白二字节小狐狸阿布洛克'):
        assert kind(piece, context) == 'prompt', piece
    assert kind('20261224 周四直播录像', context) == kind('周四直播录像', context) == 'title'


def test_what_people_say_is_left_alone(context):
    for said in ('亚瑟、安琪拉、妲己、后羿', '对面是韩信李白赵云', '不要凭文件名', '这个language我看不懂', '兔白你好', '听到这些', '录像',
                 '今天的周四直播录像开始了', '仅供参考啊', '嗯', '', '请大家忠实一点', 'サメイ', '鎖暝'):
        assert not kind(said, context), said
    assert not kind('请忠实转写实际语音', '') and not kind('第一位说话人', '第一位说话人')


def test_the_second_listening_decides():
    assert second_is_better('prompt', '请忠实转写实际语音', '') and second_is_better('prompt', '请忠实转写实际语音', '大家晚上好')
    assert second_is_better('title', '周四直播录像', '') and second_is_better('title', '周四直播录像', '嗯嗯')
    assert second_is_better('title', '周四直播录像', '那我们今天就先从昨天没打完的那个地方继续开始吧')
    assert not second_is_better('title', '周四直播录像', '周四直播录象')


def test_a_cloud_line_goes_only_when_nothing_else_is_in_it(context):
    copied = dict(text=context[:120], start=0, end=1)
    mixed = dict(text='请忠实转写实际语音今天晚上我们来打一把排位赛', start=1, end=2)
    gap = dict(text='', cloud_gap=dict(reason='blocked'), start=2, end=3)
    said = dict(text='亚瑟在哪里', start=3, end=4)
    assert without_prompt([copied, mixed, gap, said], context) == ([mixed, gap, said], 1)
    assert without_prompt([copied], '') == ([copied], 0)


def _worker(monkeypatch, tmp_path, context, answer):
    """The real worker script with a model that answers through ``answer(context, call number)``."""
    pcm = [np.full(16000, .1 + n / 10, dtype=np.float32) for n in range(3)]
    jobs = []
    for n, data in enumerate(pcm):
        np.save(tmp_path / f'{n}.npy', data, allow_pickle=False)
        jobs.append(dict(segment_id=n + 1, path=str(tmp_path / f'{n}.npy'), context=context, samples=data.size, start=n, end=n + 1,
                         pcm_sha256=hashlib.sha256(data.tobytes()).hexdigest()))
    policy = dict(version='qwen-worker-shared-float32-v1', audio_format='float32-mono-npy-v1', sample_rate=16000, batch_size=3,
                  max_new_tokens=160)
    manifest, output, calls = tmp_path / 'manifest.json', tmp_path / 'out.json', []
    manifest.write_text(json.dumps(dict(jobs=jobs, policy=policy)), 'utf8')
    cuda = types.SimpleNamespace(is_available=lambda: True, is_bf16_supported=lambda: True, empty_cache=lambda: None)

    class Qwen:
        @staticmethod
        def from_pretrained(*_a, **_k):
            return Qwen()

        def transcribe(self, *, audio, context, **_k):
            calls.append((len(audio), context))
            return [types.SimpleNamespace(text=answer(float(a[0][0]), c), confidence=None, language='Chinese') for a, c in zip(audio, context)]

    monkeypatch.setitem(sys.modules, 'torch', types.SimpleNamespace(__version__='TEST-ONLY', bfloat16='bf16', float16='fp16', cuda=cuda))
    monkeypatch.setitem(sys.modules, 'qwen_asr', types.SimpleNamespace(Qwen3ASRModel=Qwen))
    monkeypatch.setattr('twobyteasr.recognition.qwen_runtime_compat.prepare_qwen_import', lambda: None)
    monkeypatch.setattr('twobyteasr.model_integrity.verify_model_files', lambda *_a, **_k: None)
    monkeypatch.setattr(sys, 'argv', ['worker', '--manifest', str(manifest), '--output', str(output), '--model-dir', str(tmp_path)])
    runpy.run_path(str(Path(asr.__file__).resolve().parents[2] / 'qwen_asr_worker.py'), run_name='__main__')
    return json.loads(output.read_text('utf8'))['results'], calls, jobs


def test_the_worker_asks_again_without_the_prompt_and_only_for_that_window(monkeypatch, tmp_path, context):
    def answer(sound, sent):
        return '大家晚上好' if sound < .15 else (context if sent else '') if sound < .25 else ('周四直播录像' if sent else '歌声里有人喊加油')
    rows, calls, jobs = _worker(monkeypatch, tmp_path, context, answer)
    # In the third window the second listening heard about as many words as the file name has: somebody spoke, the first stays.
    assert [row['text'] for row in rows] == ['大家晚上好', '', '周四直播录像']
    assert calls == [(3, [context] * 3), (1, ['']), (1, [''])]
    assert 'prompt_echo' not in rows[0] and rows[1]['prompt_echo'] == dict(kind='prompt', letters=len(context), second_letters=0, used='second')
    # The receipt still names the prompt of the request, and no private name is written into it.
    assert all(row['context_sha256'] == hashlib.sha256(context.encode('utf8')).hexdigest() for row in rows)
    assert '亚瑟' not in json.dumps(rows, ensure_ascii=False) and '兔白' not in json.dumps(rows, ensure_ascii=False)
    assert rows[2]['prompt_echo'] == dict(kind='title', letters=6, second_letters=8, used='first')


def test_a_window_that_was_heard_costs_nothing_extra(monkeypatch, tmp_path, context):
    rows, calls, _ = _worker(monkeypatch, tmp_path, context, lambda *_: '对面是韩信李白赵云')
    assert len(calls) == 1 and all(row['text'] == '对面是韩信李白赵云' for row in rows)


def test_answers_kept_before_the_check_are_not_used_again():
    from twobyteasr.recognition.cache import cache_stage_signature
    from twobyteasr.recognition import cache
    seen = []
    digest = cache.stable_digest
    try:
        cache.stable_digest = lambda value: (seen.append(value), digest(value))[1]
        cache_stage_signature('qwen')
        cache_stage_signature('primary_qwen_local')
        cache_stage_signature('primary_moss')
    finally:
        cache.stable_digest = digest
    keys = [value for value in seen if isinstance(value, dict) and 'stage' in value]
    assert [value.get('prompt_echo') for value in keys] == [1, 1, None]
