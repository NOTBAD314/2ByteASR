"""Qwen-Audio-4-ASR: the documented request and reply, and everything the app does around them. No network, no key."""
from __future__ import annotations

import base64
import json

import numpy as np
import pytest

from twobyteasr.providers import qwen4_asr as q4
from twobyteasr.providers.cloud_asr_jobs import transcribe_chunks
from twobyteasr.providers.qwen31_asr import ASRProtocolError, flash

CN = 'https://cn-beijing.maas.qianwenaiapi.com' + '/api/v1' + q4.PATH
RATE = 16000


def word(start, end, text, mark='', **extra):
    return dict(begin_time=start, end_time=end, text=text, punctuation=mark, **dict(dict(fixed=True, speaker_id=None), **extra))


# The example of https://platform.qianwenai.com/docs/api-reference/speech-recognition/qwen-audio-asr/http-api (2026-12-31)
WORDS = [word(360, 840, '请把'), word(840, 1120, '漆'), word(1120, 1440, '原'), word(1440, 1920, '项目的'),
         word(1920, 2320, '报告'), word(2320, 2680, '发给'), word(2680, 2920, '罗'), word(2920, 3520, '柯', '，'),
         word(3760, 4240, '下周'), word(4240, 4760, '我们要'), word(4760, 5320, '上线'), word(5320, 5560, '玄'),
         word(5560, 5840, '枢'), word(5840, 6034, '系'), word(6034, 6228, '统', '。')]
TEXT = '请把漆原项目的报告发给罗柯，下周我们要上线玄枢系统。'
SENTENCE = dict(sentence_id=1, begin_time=360, end_time=6228, text=TEXT, channel_id=0, sentence_end=True, words=WORDS)
REPLY = dict(sentence=SENTENCE, text=TEXT, usage=dict(duration=6, input_tokens=0, output_tokens=0, total_tokens=0))


def sentence(number, start, end, text, **extra):
    return dict(dict(sentence_id=number, begin_time=start, end_time=end, text=text, channel_id=0, sentence_end=True, words=[]),
                **extra)


def spread(start, end, text, **extra):
    size = (end - start) / len(text)
    return [word(round(start + i * size), round(start + (i + 1) * size), letter, **extra) for i, letter in enumerate(text)]


class Reply:
    def __init__(self, packets, status=200, headers=None):
        self.packets, self.status_code = packets, status
        self.headers = {'Content-Type': 'text/event-stream', **(headers or {})}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def iter_content(self, _size):
        if self.status_code != 200:
            yield json.dumps(self.packets, ensure_ascii=False).encode()
            return
        for packet in self.packets:
            yield b'data:' + json.dumps(packet, ensure_ascii=False).encode() + b'\n\n'

    def close(self):
        pass


class Service:
    """Answers each request in turn and keeps what was sent."""
    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []

    def post(self, url, *, json, headers, **_):
        self.sent.append(dict(url=url, body=json, headers=headers))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return answer(len(self.sent)) if callable(answer) else answer


def endpoint(**extra):
    return dict(dict(model=q4.MODEL, provider=q4.PROVIDER, protocol='dashscope_asr_flash', url=CN, api_key='sk-test-secret-key',
                     speaker_source='native'), **extra)


def sound(seconds, level=.1):
    noise = np.random.default_rng(4).normal(0, level, int(seconds * RATE))
    return noise.astype(np.float32)


def recognize(service, seconds=7, **extra):
    return flash(sound(seconds), endpoint(**extra), requests_module=service)


# ------------------------------------------------------------------ request
def test_request_names_the_scene_and_streams_every_sentence():
    service = Service(Reply([REPLY]))
    recognize(service)
    sent = service.sent[0]
    assert sent['url'] == CN and sent['headers']['X-DashScope-SSE'] == 'enable'
    assert sent['body']['model'] == 'qwen-audio-4-asr'
    parameters = sent['body']['parameters']
    assert parameters['acoustic_scene'] == 'near_field'          # the service itself would assume far_field
    assert parameters['diarization_enabled'] is False and 'speaker_diarization_enabled' not in parameters
    assert parameters['format'] == 'wav' and 'vocabulary' not in parameters
    data = sent['body']['input']['messages'][-1]['content'][0]['input_audio']['data']
    assert data.startswith('data:audio/wav;base64,') and base64.b64decode(data.split(',')[1])[:4] == b'RIFF'


def test_scene_language_dialect_speakers_words_and_context_are_sent():
    service = Service(Reply([REPLY]))
    hints = q4.request_hints(dict(recording_context='洛克王国的直播'), ['漆原', '洛柯', '璇枢'])
    recognize(service, acoustic_scene='far_field', filetrans_diarize=True, keep_dialect=True, **hints)
    body = service.sent[0]['body']
    assert body['parameters']['acoustic_scene'] == 'far_field'
    assert body['parameters']['diarization_enabled'] is True and body['parameters']['keep_dialect'] is True
    assert body['parameters']['vocabulary'] == {'漆原': 4, '洛柯': 4, '璇枢': 4}
    messages = body['input']['messages']
    assert messages[0]['content'][0] == {'type': 'input_text', 'text': '洛克王国的直播'}
    assert messages[-1]['content'][0]['type'] == 'input_audio'   # documented: the sound comes last
    assert all(len(part['text']) <= 400 for message in messages[:-1] for part in message['content'])


def test_chosen_language_becomes_a_hint_also_with_speakers():
    service = Service(Reply([REPLY]))
    recognize(service, requested_language='zh', asr_request_language='zh', filetrans_diarize=True)
    parameters = service.sent[0]['body']['parameters']
    assert parameters['language_hints'] == ['zh'] and parameters['diarization_enabled'] is True


def test_long_sound_goes_out_compressed():
    from twobyteasr.providers import upload_sound
    if not upload_sound.encoder():
        pytest.skip('no encoder on this computer')
    service = Service(Reply([REPLY]))
    recognize(service, seconds=150)
    body = service.sent[0]['body']
    assert body['parameters']['format'] == 'mp3'
    assert body['input']['messages'][-1]['content'][0]['input_audio']['data'].startswith('data:audio/mpeg;base64,')
    assert len(json.dumps(body)) < 10_000_000


# ------------------------------------------------------------------ reply
def test_documented_reply_keeps_text_words_and_cost(monkeypatch):
    from twobyteasr.providers import api_usage
    calls = []
    monkeypatch.setattr(api_usage, 'record_api_call', lambda **kw: calls.append(kw))
    result = recognize(Service(Reply([REPLY])))
    assert result['text'] == TEXT and len(result['words']) == 15
    # 0.2 s earlier than the service says
    assert result['words'][7] == dict(start=2.72, end=3.32, word='柯，', sentence_id=0, channel_id=0,
                                      timestamp_source='qwen4_native_word')
    assert result['timing_granularity'] == 'word' and result['timestamp_source'] == 'qwen4_native'
    assert calls[0]['estimated_cost'] == dict(known=True, currency='CNY', low=.0012, high=.0012)


def test_older_reply_shape_is_read_too():
    result = recognize(Service(Reply([dict(output=dict(sentence=SENTENCE, text=TEXT), usage=dict(duration=6))])))
    assert result['text'] == TEXT and result['words']


def test_stream_collects_every_sentence_and_replaces_drafts():
    first = sentence(1, 0, 1000, '大家好。', words=[word(0, 500, '大家'), word(500, 1000, '好', '。')])
    draft = sentence(2, 1500, None, '我们今', sentence_end=False)
    last = sentence(2, 1500, 3000, '我们今天开始。', words=[word(1500, 2100, '我们'), word(2100, 2500, '今天'), word(2500, 3000, '开始', '。')])
    service = Service(Reply([dict(sentence=first, text='大家好。'), dict(sentence=draft, text='大家好。我们今'),
                             dict(sentence=last, text='大家好。我们今天开始。', usage=dict(duration=4))]))
    result = recognize(service, seconds=4)
    assert [part['text'] for part in result['segments']] == ['大家好。', '我们今天开始。']
    assert result['text'] == '大家好。我们今天开始。'


def running(*sentences, **extra):
    """Packets as the real service sends them: each one repeats everything from the beginning."""
    packets, text, words = [], '', []
    for number, (said, end, spoken) in enumerate(sentences, 1):
        text, words = text + said, words + spoken
        packets.append(dict(sentence=sentence(number, words[0]['begin_time'], end, text, words=list(words), **extra), text=text,
                            usage=dict(duration=9)))
    return packets


REAL = (('不是，这什么大意啊？', 3880, [word(840, 1560, '不是', '，'), word(1880, 2120, '这'), word(2120, 2640, '什么'),
                                word(2640, 3280, '大意'), word(3280, 3880, '啊', '？')]),
        ('还要红的哦，各位。', 5960, [word(4400, 4680, '还要'), word(4680, 5040, '红的'), word(5040, 5240, '哦', '，'),
                             word(5320, 5960, '各位', '。')]),
        ('不是。', 7000, [word(6400, 7000, '不是', '。')]))


def test_running_text_of_the_real_service_becomes_single_sentences():
    result = recognize(Service(Reply(running(*REAL))), seconds=9)
    assert [part['text'] for part in result['segments']] == ['不是，这什么大意啊？', '还要红的哦，各位。', '不是。']
    assert [(part['start'], part['end']) for part in result['segments']] == [(.64, 3.68), (4.2, 5.76), (6.2, 6.8)]
    assert [w['sentence_id'] for w in result['words']] == [0] * 5 + [1] * 4 + [2]
    assert result['text'] == '不是，这什么大意啊？还要红的哦，各位。不是。' and result['timing_granularity'] == 'word'


def test_running_text_with_drafts_and_new_punctuation_loses_nothing():
    packets = running(*REAL)
    draft = json.loads(json.dumps(packets[1]))
    draft['sentence'].update(sentence_end=False, end_time=None, text='不是，这什么大意啊？还要', words=draft['sentence']['words'][:6])
    packets[1]['sentence']['text'] = '不是，这什么大意啊，还要红的哦，各位。'
    result = recognize(Service(Reply([packets[0], draft, *packets[1:]])), seconds=9)
    assert [part['text'] for part in result['segments']] == ['不是，这什么大意啊？', '还要红的哦，各位。', '不是。']
    # A draft that got a number of its own is not a sentence either.
    draft['sentence']['sentence_id'] = 77
    result = recognize(Service(Reply([packets[0], draft, *packets[1:]])), seconds=9)
    assert [part['text'] for part in result['segments']] == ['不是，这什么大意啊？', '还要红的哦，各位。', '不是。']


def test_lateness_is_taken_out_without_going_below_zero():
    rows = running(('好的呢我来', 900, [word(80, 240, '好的'), word(240, 480, '呢'), word(480, 640, '我'), word(640, 900, '来')]))
    words = recognize(Service(Reply(rows)), seconds=9)['words']
    clock = [t for w in words for t in (w['start'], w['end'])]
    assert clock[0] == 0 and clock == sorted(clock) and all(w['end'] > w['start'] for w in words)
    assert (words[-1]['start'], words[-1]['end']) == (.44, .7)


def test_unfinished_stream_is_not_taken_for_a_result():
    with pytest.raises(ASRProtocolError, match='未完成'):
        recognize(Service(Reply([dict(sentence=sentence(1, 0, None, '大家', sentence_end=False), text='大家')])))


def test_words_the_service_only_divided_are_not_called_measured():
    text = '我是甲我来开场'
    one = sentence(1, 0, 3000, text, speaker_id=0, words=spread(0, 3000, text, speaker_id=0))
    result = recognize(Service(Reply([dict(sentence=one, sentences=[dict(one, words=None)], text=text)])),
                       filetrans_diarize=True)
    assert result['words'] == [] and result['repairs']['spread_words'] == 7
    assert result['timing_granularity'] == 'sentence'
    assert (result['segments'][0]['start'], result['segments'][0]['end']) == (0, 3)


def test_words_divided_draft_by_draft_are_found_too():
    # Real reply with speakers: every draft was divided on its own, a few milliseconds off the whole sentence.
    words = [word(1280, 1650, '唉', '，'), word(1650, 2205, '这个是'), word(2205, 2760, '不错', '，'), word(2760, 3315, '你这个'),
             word(3315, 3685, '想法'), word(3685, 4240, '不错', '。'), word(4240, 4620, '因为'), word(4620, 5000, '首先'),
             word(5000, 5760, '就是说', '。')]
    rows = [sentence(1, 1280, 5760, '唉，这个是不错，你这个想法不错。因为首先就是说。', speaker_id=0, words=words),
            sentence(2, 5760, 6720, '让那些。', speaker_id=1, words=[word(5760, 6000, '让'), word(6000, 6720, '那些', '。')])]
    result = recognize(Service(Reply([dict(sentence=rows[0], sentences=rows, text=rows[0]['text'] + rows[1]['text'])])),
                       filetrans_diarize=True)
    assert result['words'] == [] and result['repairs']['spread_words'] == 11      # the short sentence as well
    assert [(part['start'], part['end']) for part in result['segments']] == [(1.28, 5.76), (5.76, 6.72)]    # not late


def test_measured_words_are_not_mistaken_for_divided_ones():
    assert q4.measured([SENTENCE]) and q4.measured([SENTENCE], speakers=True)
    short = sentence(1, 0, 900, '好的呢', words=spread(0, 900, '好的呢'))
    assert q4.measured([short]) and not q4.measured([short], speakers=True)       # too few to judge


def test_two_people_at_once_keep_their_own_sentences():
    rows = [sentence(1, 0, 3000, '你先别走我还没说完', speaker_id=0), sentence(2, 1000, 2500, '我知道了', speaker_id=1)]
    for row in rows:
        row.pop('words')
    result = recognize(Service(Reply([dict(sentence=rows[-1], sentences=rows, text='你先别走我还没说完我知道了')])),
                       filetrans_diarize=True)
    assert [(part['speaker'], part['start'], part['end']) for part in result['segments']] == [(0, 0, 3), (1, 1, 2.5)]
    assert result['native_diarization'] is True


def test_text_without_a_sentence_is_kept_where_it_stands():
    row = sentence(2, 4000, 6000, '后半句。', words=[word(4000, 5000, '后半'), word(5000, 6000, '句', '。')])
    result = recognize(Service(Reply([dict(sentence=row, text='前半句，后半句。')])))
    assert result['text'] == '前半句，后半句。' and result['repairs']['untimed_letters'] == 3
    lost = result['segments'][0]
    assert (lost['text'], lost['start'], lost['end'], lost['timestamp_source']) == ('前半句，', 0, 3.8, 'request_bounds_coarse')


def test_end_a_little_past_the_sound_is_trimmed():
    row = sentence(1, 0, 7030, '你好', words=[word(0, 3000, '你'), word(3000, 7000, '好')])
    assert recognize(Service(Reply([dict(sentence=row, text='你好')])), filetrans_diarize=True)['segments'][0]['end'] == 7


def test_only_the_apps_own_context_is_taken_for_an_echo():
    from twobyteasr.recognition.prompt_echo import without_prompt
    names = ['圣剑王子', '圣羽翼王', '火花', '喵喵', '水蓝蓝', '格兰球']
    made = endpoint(**q4.request_hints(dict(recording_context='今天我们来玩洛克王国世界的新赛季'), names))
    own = q4.own_context(made)
    assert len(own) == 1 and len(made['filetrans_context']) == 2
    said = [dict(text='今天我们来玩洛克王国世界的新赛季'), dict(text='圣剑王子圣羽翼王'), dict(text='喵喵水蓝蓝')]
    assert without_prompt(said, own[0]) == (said, 0)
    copied = [dict(text='本场规范词仅实际提到时采用保持大小写和数字'), dict(text='、'.join(names) + '。')]
    assert without_prompt(copied, own[0]) == ([], 2)


def test_a_pairing_can_use_it_and_starts_at_the_site_in_use():
    from types import SimpleNamespace
    from twobyteasr.app.pairing_desk import PairingDesk
    from twobyteasr.app.pairing_sets import ModelSet, name_of
    chosen = ModelSet().with_role('primary', 'cloud:qwen_audio_4')
    assert name_of('primary', 'cloud:qwen_audio_4') == 'Qwen Audio 4' and chosen.cloud() == 'qwen_audio_4'
    from twobyteasr.app.ui import ASR_API_PRESETS
    for provider in ('qwen_cloud_filetrans', 'qwen31_filetrans'):
        saved = dict(qwen_asr_api_provider=provider, qwen_asr_api_url=ASR_API_PRESETS[provider]['url'])
        window = SimpleNamespace(legacy=SimpleNamespace(RUNTIME_SETTINGS=dict(models=saved)))
        desk = SimpleNamespace(window=window)
        desk.service_for = lambda cloud, desk=desk: PairingDesk.service_for(desk, cloud)
        made = PairingDesk.endpoint(desk, chosen)
        assert made['qwen_asr_api_provider'] == 'qwen_audio_4' and made['qwen_asr_api_model'] == 'qwen-audio-4-asr'
        assert made['qwen_asr_api_url'] == q4.starting_url(saved['qwen_asr_api_url'])


# ------------------------------------------------------------------ refusals
def refused(status, code, message):
    return Reply(dict(code=code, message=message, request_id='r-1'), status)


def test_refusal_says_why_and_never_shows_the_key():
    with pytest.raises(ASRProtocolError) as caught:
        recognize(Service(refused(401, 'InvalidApiKey', 'Invalid API-key provided: sk-test-secret-key')))
    said = str(caught.value) + caught.value.problem.text()
    assert 'InvalidApiKey' in said and 'sk-test-secret-key' not in said
    assert caught.value.definite_rejection and not caught.value.retryable


def test_missing_model_names_the_places_that_have_it():
    with pytest.raises(ASRProtocolError) as caught:
        recognize(Service(refused(404, 'ModelNotFound', 'Model not exist.')))
    assert '北京' in caught.value.problem.text()


def test_silence_and_review_leave_a_mark_and_the_rest_goes_on(tmp_path, monkeypatch):
    from twobyteasr.providers import network_policy
    answers = {1: Reply([REPLY]), 2: refused(400, 'DataInspectionFailed', 'Input data may contain inappropriate content.'),
               3: refused(400, 'CLIENT_ERROR', 'ASR_RESPONSE_HAVE_NO_WORDS')}
    service = Service(lambda n: answers[n])
    monkeypatch.setattr(network_policy, 'post', service.post)
    monkeypatch.setattr(q4, 'ranges', lambda audio: [(i * 7 * RATE, (i + 1) * 7 * RATE) for i in range(3)])
    rows = transcribe_chunks(sound(21), endpoint(), tmp_path)
    gaps = [row['cloud_gap']['reason'] for row in rows if row.get('cloud_gap')]
    assert gaps == ['content_blocked', 'provider_no_words'] and rows[0]['text'] == TEXT
    transcribe_chunks(sound(21), endpoint(), tmp_path)
    assert len(service.sent) == 3                                    # nothing is paid for twice


def test_busy_service_is_asked_again_and_a_broken_line_is_not(tmp_path, monkeypatch):
    from twobyteasr.providers import adaptive_chunks, network_policy
    monkeypatch.setattr(adaptive_chunks, 'RETRY_SECONDS', 0, raising=False)
    service = Service(refused(429, 'Throttling.RateQuota', 'Requests rate limit exceeded'), Reply([REPLY]))
    monkeypatch.setattr(network_policy, 'post', service.post)
    assert transcribe_chunks(sound(7), endpoint(), tmp_path / 'busy')[0]['text'] == TEXT and len(service.sent) == 2

    def broken(*_a, **_k):
        broken.calls += 1
        raise OSError('connection reset')
    broken.calls = 0
    monkeypatch.setattr(network_policy, 'post', broken)
    for _ in range(2):
        with pytest.raises(Exception):
            transcribe_chunks(sound(7), endpoint(), tmp_path / 'broken')
    assert broken.calls == 1


# ------------------------------------------------------------------ long recordings
def test_long_recording_is_cut_without_a_gap_inside_the_limit():
    audio = sound(700, .05)
    audio[int(281.0 * RATE):int(281.6 * RATE)] = 0
    ranges = list(q4.ranges(audio))
    assert ranges[0][0] == 0 and ranges[-1][1] == len(audio)
    assert all(a[1] == b[0] for a, b in zip(ranges, ranges[1:]))
    assert max(b - a for a, b in ranges) <= 300 * RATE


def test_pieces_return_to_the_time_of_the_recording_and_keep_their_own_voices(tmp_path, monkeypatch):
    from twobyteasr.providers import network_policy
    row = sentence(1, 500, 2500, '一起出发吧朋友们', speaker_id=0)
    service = Service(Reply([dict(sentence=row, sentences=[row], text=row['text'])]))
    monkeypatch.setattr(network_policy, 'post', service.post)
    monkeypatch.setattr(q4, 'ranges', lambda audio: [(0, 7 * RATE), (7 * RATE, 14 * RATE)])
    rows = transcribe_chunks(sound(14), endpoint(filetrans_diarize=True), tmp_path)
    assert [(row['start'], row['end']) for row in rows] == [(.5, 2.5), (7.5, 9.5)]
    assert len({row['speaker'] for row in rows}) == 2               # the voice check joins them later, not the number


def test_scene_context_and_words_belong_to_the_cache(tmp_path):
    from twobyteasr.providers.cloud_asr_jobs import job_root
    audio = sound(3)
    roots = {str(job_root(audio, endpoint(**extra), tmp_path)) for extra in (
        {}, dict(acoustic_scene='near_field'), dict(acoustic_scene='far_field'), dict(filetrans_diarize=True),
        q4.request_hints({}, ['洛柯']), q4.request_hints(dict(recording_context='直播'), []))}
    assert len(roots) == 6


# ------------------------------------------------------------------ addresses, prices, keys
def test_prices_follow_the_region():
    assert q4.cost(CN, 3600)['high'] == .72
    assert q4.cost('https://ap-southeast-1.maas.qwencloudapi.com', 3600)['high'] == pytest.approx(.7884)
    assert q4.cost('https://ws-1.eu-central-1.maas.aliyuncs.com', 3600)['high'] == pytest.approx(.7884)
    assert q4.cost('https://example.com', 3600) == {'known': False}


@pytest.mark.parametrize('saved, wanted', [
    ('', 'cn-beijing.maas.qianwenaiapi.com'), ('https://api.mosi.cn/v1', 'cn-beijing.maas.qianwenaiapi.com'),
    ('https://maas.qwencloudapi.com/api/v1/services/audio/asr/transcription', 'ap-southeast-1.maas.qwencloudapi.com'),
    ('https://dashscope.aliyuncs.com/api/v1' + q4.PATH, 'dashscope.aliyuncs.com'),
    ('https://ws-9.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/asr/transcription', 'ws-9.cn-beijing.maas.aliyuncs.com')])
def test_first_use_starts_at_the_company_already_used(saved, wanted):
    assert q4.starting_url(saved) == f'https://{wanted}/api/v1{q4.PATH}'


def test_key_of_the_same_company_is_reused_and_another_companys_is_not(monkeypatch):
    from twobyteasr.providers import llm_config
    saved = {'API__qwen_cloud_filetrans__maas.qianwenaiapi.com': 'cn-key', 'API__qwen31_filetrans__dashscope.aliyuncs.com': 'bailian-key'}
    monkeypatch.setattr(llm_config, 'read_secret_value', lambda name: (saved.get(name, ''), 'test'))
    read = lambda url: llm_config.read_asr_api_key('qwen_audio_4', url)[0]
    assert read(CN) == 'cn-key'
    assert read('https://dashscope.aliyuncs.com/api/v1' + q4.PATH) == 'bailian-key'
    assert read('https://ap-southeast-1.maas.qwencloudapi.com/api/v1' + q4.PATH) == ''
    assert read('https://eu-central-1.maas.qianwenaiapi.com/api/v1' + q4.PATH) == ''   # another region, another key
    saved['API__qwen_audio_4__cn-beijing.maas.qianwenaiapi.com'] = 'own-key'
    assert read(CN) == 'own-key'


def test_only_official_addresses_that_have_the_model_are_accepted():
    from twobyteasr.providers.api_endpoints import EndpointInputError
    from twobyteasr.providers.llm_config import validate_qwen_asr_endpoint
    validate_qwen_asr_endpoint(endpoint())
    for wrong in ('https://dashscope-us.aliyuncs.com', 'https://example.com/api/v1'):
        with pytest.raises(EndpointInputError):
            q4.endpoint_url(wrong)
    with pytest.raises(RuntimeError):
        validate_qwen_asr_endpoint(endpoint(url='https://cn-beijing.maas.qianwenaiapi.com/api/v1/services/audio/asr/transcription'))


# ------------------------------------------------------------------ settings, menu, setup page
def test_settings_default_to_a_near_microphone_and_survive_a_restart(tmp_path):
    import copy
    from twobyteasr.storage.settings import DEFAULT_SETTINGS, _merge_known_settings
    models = DEFAULT_SETTINGS['models']
    assert models['qwen_audio_4_scene'] == 'near_field' and models['qwen_audio_4_diarize'] is True
    changed = dict(qwen_audio_4_scene='far_field', qwen_audio_4_diarize=False, qwen_audio_4_context='洛克王国')
    saved = json.loads(json.dumps(dict(models=dict(models, **changed))))
    loaded = _merge_known_settings(copy.deepcopy(DEFAULT_SETTINGS), saved)
    loaded = (loaded[0] if isinstance(loaded, tuple) else loaded)['models']
    assert {name: loaded[name] for name in changed} == changed
    assert q4.options(dict(qwen_audio_4_scene='nonsense'))['acoustic_scene'] == 'near_field'


def test_settings_reach_the_request():
    from twobyteasr.providers.asr_api_process import cache_hint_signature, qwen_diarize_hint
    from twobyteasr.providers.llm_config import qwen_asr_endpoint_from_settings
    models = dict(qwen_asr_api_provider=q4.PROVIDER, qwen_asr_api_protocol='dashscope_asr_flash', qwen_asr_api_model=q4.MODEL,
                  qwen_asr_api_url=CN, qwen_audio_4_scene='far_field', qwen_audio_4_diarize=True, qwen_audio_4_context='开黑')
    made = qwen_asr_endpoint_from_settings(dict(models=models))
    assert (made['acoustic_scene'], made['recording_context']) == ('far_field', '开黑')
    assert qwen_diarize_hint(made, dict(models=models)) == {'filetrans_diarize': True}
    assert qwen_diarize_hint(dict(provider=q4.PROVIDER, model=q4.MODEL), {}) == {'filetrans_diarize': True}
    assert qwen_diarize_hint(made, dict(models=dict(models, qwen_audio_4_diarize=False))) == {'filetrans_diarize': False}
    signatures = {json.dumps(cache_hint_signature(made, dict(models=dict(models, **change)), 'auto')) for change in (
        {}, dict(qwen_audio_4_scene='near_field'), dict(qwen_audio_4_diarize=False), dict(qwen_audio_4_context=''))}
    assert len(signatures) == 4


def test_menu_setup_page_and_price_know_the_model():
    from twobyteasr.app.ui import ASR_API_PRESETS
    from twobyteasr.local_models.model_languages import language_support
    from twobyteasr.local_models.model_picker_copy import picker_copy
    from twobyteasr.local_models.model_workshop import CANONICAL_MODEL_ORDER, _PRIMARY_TAB_API_MODELS
    from twobyteasr.providers import api_setup_catalog as catalog
    from twobyteasr.providers.cloud_api_test import estimate_test_cost
    from twobyteasr.recognition.asr_capabilities import cloud_capability
    assert ASR_API_PRESETS['qwen_audio_4']['model'] == q4.MODEL and ASR_API_PRESETS['qwen_audio_4']['url'] == CN
    assert ASR_API_PRESETS['qwen_audio_flash']['model'] == 'qwen-audio-3.1-asr-flash'      # 3.1 stays as it was
    assert 'qwen_audio_4' in _PRIMARY_TAB_API_MODELS and 'qwen_audio_4' in CANONICAL_MODEL_ORDER
    assert picker_copy('qwen_audio_4', 'primary').price == '0.72 元 / 小时' and language_support('qwen_audio_4')
    capability = cloud_capability(endpoint())
    assert capability.native_speakers and not capability.speaker_conflict and capability.max_request_seconds == 300
    for site, host in (('cn', CN), ('intl', 'https://ap-southeast-1.maas.qwencloudapi.com'), ('bailian', 'https://dashscope.aliyuncs.com')):
        guide = catalog.guide_for('qwen_audio_4', url=host)
        assert guide is catalog.QWEN4_GUIDES[site] and guide.guide_path().is_file()
    assert sum(guide.key == 'qwen_audio_4' for guide in catalog.ALL_GUIDES) == 1
    assert estimate_test_cost(endpoint(), seconds=10).startswith('约 ¥0.0020')


def test_the_comparison_tool_asks_for_the_models_the_app_asks_for():
    import importlib.util
    from pathlib import Path
    from twobyteasr.app.ui import ASR_API_PRESETS
    spec = importlib.util.spec_from_file_location('compare_cloud_asr', Path(__file__).resolve().parents[1] / 'scripts' / 'compare_cloud_asr.py')
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    for provider, (protocol, model, url) in tool.PRESETS.items():
        preset = ASR_API_PRESETS[provider]
        assert (protocol, model) == (preset['protocol'], preset['model']) and url in ('', preset['url'])


def test_the_comparison_tool_never_passes_its_limit(tmp_path):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location('compare_cloud_asr', Path(__file__).resolve().parents[1] / 'scripts' / 'compare_cloud_asr.py')
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    assert tool.Purse(tmp_path / 'a.json', 500).limit == 10
    purse = tool.Purse(tmp_path / 'purse.json', 1.0)
    assert purse.reserve('one', .4) and purse.reserve('two', .4) and not purse.reserve('three', .4)
    purse.settle('one', 'answered', .1)
    assert purse.reserve('three', .4) and not purse.reserve('four', .4)
    purse.settle('three', 'failed', .4)
    assert not tool.Purse(tmp_path / 'purse.json', 1.0).reserve('three', .4)      # asking again counts on top
