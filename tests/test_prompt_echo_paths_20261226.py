"""The recognition prompt must not reach a caption on any path, and speech that contains its words must stay (2026-12-26)."""
import copy
import types

import numpy as np
import pytest

from twobyteasr.recognition import asr
from twobyteasr.recognition.prompt_echo import kind, only_prompt, second_is_better, without_prompt

NAMES = ['五条悟', '九条裟罗', '初音未来', '艾尔登法环', 'Elden Ring', 'APEX', '兔白', '小狐狸', '开门大吉']
TITLES = ['20261224 周四直播录像', 'Elden Ring Boss Fight Part 12 (No Commentary)', '【実況】深夜の雑談配信 #42', '五条悟', '12', '嗯']


def prompt(monkeypatch, title, names=(), scene=None):
    from twobyteasr.glossary import terminology
    from twobyteasr.recognition import content_scene
    monkeypatch.setattr(terminology, 'runtime_snapshot', lambda: None)
    monkeypatch.setattr(terminology, 'recognition_hotwords', lambda _s: list(names))
    monkeypatch.setattr(terminology, 'recognition_hotword_readings', lambda _s, _t: {})
    if scene:
        monkeypatch.setattr(content_scene, 'runtime_content_scene', lambda: types.SimpleNamespace(summary=lambda: scene, to_dict=dict))
    return asr.build_qwen_asr_context(f'D:/录像/{title}.mp4')


# What a model hands back over music or silence --------------------------------

@pytest.mark.parametrize('title', TITLES)
@pytest.mark.parametrize('names', [(), NAMES], ids=['no glossary', 'glossary'])
def test_the_whole_prompt_is_a_copy_whatever_the_film_is_called(monkeypatch, title, names):
    context = prompt(monkeypatch, title, names)
    for copied in (context, context[:60], context[30:], asr.clean_subtitle_text(context), context.replace('，', ' ').replace('。', ' ')):
        assert kind(copied, context) == 'prompt' and only_prompt(copied, context), copied


@pytest.mark.parametrize('scene', ['domain=艾尔登法环; source=glossary; type=game; language=zh; glossaries=elden@3',
                                   'domain=unknown; source=none; type=general; language=en; glossaries=none'])
def test_the_english_part_and_the_language_hint_are_recognised(monkeypatch, scene):
    context = prompt(monkeypatch, '12', scene=scene)
    assert kind(scene, context) == kind('当前字幕场景：' + scene, context) == 'prompt'
    assert only_prompt(scene, context)
    # Single words of it are ordinary English.
    for said in ('what language is this', 'the source type is unknown', 'language', 'none', 'general', '艾尔登法环'):
        assert not kind(said, context), said


def test_the_list_of_names_is_a_copy_only_in_its_own_order(monkeypatch):
    context = prompt(monkeypatch, '周四直播录像', NAMES)
    assert kind('、'.join(NAMES), context) == kind(''.join(NAMES[1:6]), context) == 'prompt'
    for said in ('五条悟九条裟罗初音未来', '初音未来、五条悟、艾尔登法环、九条裟罗、兔白', '五条悟', 'Elden Ring', 'elden ring 和 APEX'):
        assert not kind(said, context), said


# What people say ---------------------------------------------------------------

@pytest.mark.parametrize('said', [
    '五条悟的领域展开太强了', '我今天抽到了九条裟罗', '初音未来的歌我都会唱', '兔白你好呀', '艾尔登法环我打了三百个小时',
    '你听我说这个文件名不要乱改', '这个场景我见过', '不得补写作业了', '请大家保持安静', '我们来看一下实际语音效果', '仅供参考仅供参考',
    '用户已确认订单', '大家好这里是周四直播录像的第二部分', '小狐狸和兔白一起开门大吉', '这些专名你读对了吗'])
def test_speech_with_words_of_the_prompt_stays(monkeypatch, said):
    context = prompt(monkeypatch, '周四直播录像', NAMES)
    assert not kind(said, context)
    row = dict(text=said, start=1, end=3)
    assert without_prompt([row], context) == ([row], 0)


def test_a_streamer_reading_out_part_of_the_prompt_keeps_the_rest(monkeypatch):
    """A cloud line with anything of its own in it is never left out."""
    context = prompt(monkeypatch, '周四直播录像', NAMES)
    row = dict(text='它写着请忠实转写实际语音然后我就笑了', start=1, end=3)
    assert kind(row['text'], context) == 'prompt' and without_prompt([row], context) == ([row], 0)


def test_a_film_named_after_what_is_said_keeps_the_line(monkeypatch):
    context = prompt(monkeypatch, '五条悟')
    assert kind('五条悟', context) == 'title'
    assert not second_is_better('title', '五条悟', '五条吴') and second_is_better('title', '五条悟', '')
    assert without_prompt([dict(text='五条悟', start=0, end=1)], context)[1] == 0
    assert not kind('嗯', prompt(monkeypatch, '嗯')) and not kind('12', prompt(monkeypatch, '12'))


# Paths -------------------------------------------------------------------------

@pytest.fixture
def cloud(monkeypatch, tmp_path):
    """``asr_api_process.transcribe`` with a worker that first publishes parts of a long film, then the whole answer."""
    from twobyteasr.providers import asr_api_process, llm_config
    from twobyteasr.recognition import cache
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    events, ready = [], []
    monkeypatch.setattr(cache, 'record_run_event', lambda name, **more: events.append((name, more)))
    endpoint = dict(provider='custom', protocol='openai_transcription', url='https://example.invalid/v1', api_key='x', model='some-asr')
    monkeypatch.setattr(llm_config, 'qwen_asr_endpoint_from_settings', lambda *_: dict(endpoint))
    monkeypatch.setattr(llm_config, 'validate_qwen_asr_endpoint', lambda *_: None)
    film = tmp_path / '周四直播录像.wav'
    film.write_bytes(b'x')
    monkeypatch.setattr(asr, 'media_cache_context', lambda _p: {})

    def go(rows_of):
        def worker(*_a, input_text, event_handler, **_k):
            import json
            context = json.loads(input_text)['context']
            rows = rows_of(context)
            event_handler(dict(kind='asr_shard_ready', payload=dict(request_index=0, request_total=1, rows=copy.deepcopy(rows))))
            event_handler(dict(kind='cue_delta', payload=dict(manifest_key='k', cues=[
                dict(id=str(n), start_ms=n * 1000, end_ms=n * 1000 + 900, text=row['text']) for n, row in enumerate(rows)])))
            return dict(results=rows)
        monkeypatch.setattr(asr, '_run_isolated_asr_worker', worker)
        run = RuntimeContext(task_language='zh', primary_ready_callback=ready.append)
        with activate_runtime_context(run):
            rows = asr_api_process.transcribe(str(film), [dict(start=0, end=2, audio=(np.zeros(32000, 'f4'), 16000))],
                                                        publish_primary=True)
        return rows, ready, run.asr_provisional_cues, events
    return go


def test_a_long_film_from_a_cloud_service_never_shows_the_prompt(cloud):
    said = dict(text='五条悟太强了', start=1.0, end=2.0)
    rows, ready, cues, events = cloud(lambda context: [dict(text=context, start=0.0, end=1.0), dict(said)])
    assert [row['text'] for row in rows] == ['五条悟太强了']
    assert [[row['text'] for row in part['rows']] for part in ready] == [['五条悟太强了']]      # grouped before the end
    assert [cue['text'] for cue in cues] == ['五条悟太强了']                                    # and shown while it runs
    assert [more['rows_left_out'] for name, more in events if name == 'qwen_prompt_echo'] == [1]


def test_a_part_with_nothing_but_the_prompt_is_an_empty_part(cloud):
    rows, ready, _cues, _events = cloud(lambda context: [dict(text=context, start=0.0, end=1.0)])
    assert rows == [] and [part['rows'] for part in ready] == [[]]


def test_an_ordinary_cloud_answer_is_passed_on_unchanged(cloud):
    spoken = [dict(text='请大家保持安静', start=0.0, end=1.0), dict(text='周四直播录像', start=1.0, end=2.0)]
    rows, ready, cues, events = cloud(lambda _context: copy.deepcopy(spoken))
    assert rows == spoken and ready[0]['rows'] == spoken and len(cues) == 2
    assert not [name for name, _ in events if name == 'qwen_prompt_echo']
