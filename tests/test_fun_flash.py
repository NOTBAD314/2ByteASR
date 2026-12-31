"""Network-free checks for the recording snapshot, never the realtime model."""
import base64
import json
import wave
from unittest.mock import Mock

import pytest
import requests

from twobyteasr.providers import fun_flash as flash


def packet(text='Hello啊！', begin=100, sid=1):
    sentence = dict(begin_time=begin, end_time=begin+300, sentence_id=sid,
                    channel_id=0, text=text, sentence_end=True,
                    words=[dict(text=text[:-1], punctuation=text[-1], fixed=True,
                                begin_time=begin, end_time=begin+300)])
    return dict(output=dict(text=text, sentence=sentence), usage=dict(duration=1))


def reply(data, status=200):
    r = requests.Response()
    r.status_code = status
    r._content = data if isinstance(data, bytes) else json.dumps(data).encode()
    r._content_consumed = True
    r.headers['Retry-After'] = '2'
    return r


def write(path, frames):
    with wave.open(str(path), 'wb') as f:
        f.setparams((1, 2, 16000, 0, 'NONE', ''))
        f.writeframes(bytes(frames * 2))


@pytest.fixture
def case(tmp_path, monkeypatch):
    wav = tmp_path / 'segment.wav'
    write(wav, 16000)
    post = Mock(return_value=reply(packet()))
    record = Mock()
    monkeypatch.setattr(flash.cloud_http_post, 'post', post)
    monkeypatch.setattr(flash.api_usage, 'record_api_call', record)
    return dict(wav=wav, key='mock-credential', terms=[], language='auto', speakers=False,
                checkpoint=tmp_path / 'checkpoint', cancel=lambda: False), post, record


def test_auto_and_scope(case):
    args, post, record = case
    result = flash.transcribe(**args)
    assert result['raw'] == packet()
    assert result['words'] == [dict(start=.1, end=.4, text='Hello啊！')]
    assert result['events'] == []
    assert result['segments'][0]['timestamp_source'] == 'fun_flash_native_sentence'
    assert result['estimated_cost']['high'] == '0.00022'
    assert post.call_count == record.call_count == 1
    assert post.call_args.args[0] == 'https://dashscope.aliyuncs.com' + flash.PATH
    body = post.call_args.kwargs['json']
    assert body['model'] == 'fun-asr-flash-2026-06-15'
    assert body['parameters'] == dict(format='wav', sample_rate='16000')
    data = body['input']['messages'][0]['content'][0]['input_audio']['data']
    assert data.startswith('data:audio/wav;base64,')
    assert base64.b64decode(data.split(',')[1]) == args['wav'].read_bytes()
    assert args['key'] not in str(record.call_args)


def test_hints_and_region(case):
    args, post, _ = case
    args.update(terms=['黑白龙', '黑白龙', 'a'*500], language='zh',
                context='游戏直播', region='ap-southeast-1', workspace_id='ws-example',
                vocabulary_id='vocab', vocabulary_model=flash.MODEL)
    result = flash.transcribe(**args)
    assert post.call_args.args[0] == 'https://ws-example.ap-southeast-1.maas.aliyuncs.com' + flash.PATH
    body = post.call_args.kwargs['json']
    assert body['parameters']['language_hints'] == ['zh']
    assert body['parameters']['vocabulary_id'] == 'vocab'
    context, terms, audio = body['input']['messages']
    assert context['content'][0]['text'] == '游戏直播'
    assert terms['content'][0]['text'].count('黑白龙') == 1
    assert audio['content'][0]['type'] == 'input_audio'
    assert result['hint_counts'] == dict(context_terms=1, omitted_terms=1)
    assert result['estimated_cost']['high'] == '0.00026'


@pytest.mark.parametrize('bad', [
    dict(url='https://dashscope.aliyuncs.com.other.net/api/v1'),
    dict(url='http://dashscope.aliyuncs.com'),
    dict(url='https://user@dashscope.aliyuncs.com'),
    dict(url='https://dashscope-intl.aliyuncs.com', region='cn-beijing'),
    dict(language='unknown'), dict(model='fun-asr'), dict(speakers=True),
    dict(vocabulary_id='other'), dict(context='a'*401), dict(key='sk-sp-test'),
])
def test_refuse_before_network(case, bad):
    args, post, record = case
    with pytest.raises(flash.ASRProtocolError):
        flash.transcribe(**{**args, **bad})
    post.assert_not_called()
    record.assert_not_called()


def test_five_minutes_sse_revisions(case):
    args, post, _ = case
    write(args['wav'], 4800001)
    with pytest.raises(flash.ASRProtocolError):
        flash.transcribe(**args)
    post.assert_not_called()
    write(args['wav'], 4800000)
    pending = packet('别。')
    pending['output']['sentence']['sentence_end'] = False
    last = packet('哈！', 500, 2)
    last['output']['text'] = 'Hello啊！哈！'
    sequence = [pending, packet(), last]
    post.return_value = reply(b''.join(b'data:' + json.dumps(p).encode() + b'\n\n' for p in sequence))
    result = flash.transcribe(**args)
    assert result['text'] == 'Hello啊！哈！'
    assert [w['text'] for w in result['words']] == ['Hello啊！', '哈！']
    assert result['raw'] == sequence
    assert post.call_args.kwargs['headers']['X-DashScope-SSE'] == 'enable'


@pytest.mark.parametrize('bad', [
    {'output': {'output': {'model': 'fun-asr', 'text': 'wrong'}}},
    {'output': {}}, {'output': {'model': 'fun-asr', 'text': 'wrong'}},
    {'model': 'fun-asr-realtime', **packet()}, {'code': 'Error', 'message': 'mock-credential'},
    packet(begin=2000), b'{"output":{},"output":{}}', b'data:{"output":{}',
])
def test_unsafe_response(case, bad):
    args, post, record = case
    post.return_value = reply(bad)
    with pytest.raises((flash.ASRProtocolError, flash.SubmissionUncertain)) as error:
        flash.transcribe(**args)
    assert 'mock-credential' not in str(error.value)
    assert record.call_count == post.call_count == 1
    assert record.call_args.kwargs['estimated_cost'] == {'known': False}


def test_mismatched_words_never_drop_prefix(case):
    args, post, _ = case
    data = packet()
    data['output']['text'] = '早上好！Hello啊！'
    post.return_value = reply(data)
    result = flash.transcribe(**args)
    assert result['text'] == data['output']['text']
    assert result['words'] == []
    assert result['timing_granularity'] == 'coarse'


@pytest.mark.parametrize('status', [401, 429, 503])
def test_no_paid_retry(case, status):
    args, post, _ = case
    post.return_value = reply(dict(message='mock-credential'), status)
    with pytest.raises(flash.ASRProtocolError) as error:
        flash.transcribe(**args)
    assert 'mock-credential' not in str(error.value)
    assert error.value.retryable is (status == 429)
    assert error.value.retry_after == 2
    assert post.call_count == 1


def test_cancel_and_timeout(case):
    args, post, record = case
    with pytest.raises(InterruptedError):
        flash.transcribe(**{**args, 'cancel': lambda: True})
    post.assert_not_called()
    post.side_effect = TimeoutError('mock-credential')
    with pytest.raises(flash.SubmissionUncertain) as error:
        flash.transcribe(**args)
    assert 'mock-credential' not in str(error.value)
    assert post.call_count == record.call_count == 1

def test_resume_after_paid_success(case):
    args, post, record = case
    first = flash.transcribe(**args)
    replay = flash.transcribe(**args)
    assert first['was_cached'] is False and replay == dict(first, was_cached=True)
    assert post.call_count == record.call_count == 1
    assert args['key'] not in args['checkpoint'].read_text('utf8')
    with pytest.raises(RuntimeError, match='不匹配'):
        flash.transcribe(**{**args, 'language': 'ja'})
    assert post.call_count == 1


def test_rejection_allows_explicit_retry(case):
    args, post, _ = case
    post.return_value = reply({}, 429)
    with pytest.raises(flash.ASRProtocolError):
        flash.transcribe(**args)
    post.return_value = reply(packet())
    assert flash.transcribe(**args)['text'] == 'Hello啊！'
    assert post.call_count == 2


def test_no_duplicate_after_uncertain_dispatch(case):
    args, post, record = case
    post.side_effect = requests.Timeout()
    for _ in range(2):
        with pytest.raises(flash.SubmissionUncertain):
            flash.transcribe(**args)
    assert post.call_count == record.call_count == 1


def test_do_not_cache_signed_response(case):
    args, post, _ = case
    post.return_value = reply(dict(packet(), reflected='https://example.invalid/audio?signature=private'))
    with pytest.raises(flash.ASRProtocolError):
        flash.transcribe(**args)
    assert 'private' not in args['checkpoint'].read_text('utf8')


def test_reject_unfinished_sentence_even_on_clean_http_end(case):
    args, post, _ = case
    partial = packet()
    partial['output']['sentence']['sentence_end'] = False
    post.return_value = reply(b'data:' + json.dumps(partial).encode() + b'\n\n')
    with pytest.raises(flash.ASRProtocolError) as error:
        flash.transcribe(**args)
    assert error.value.category == 'incomplete_result'


def test_unstable_words_keep_sentence_only(case):
    args, post, _ = case
    response = packet()
    response['output']['sentence']['words'][0]['fixed'] = False
    post.return_value = reply(response)
    result = flash.transcribe(**args)
    assert result['words'] == []
    assert result['text'] == 'Hello啊！'
    assert result['timing_granularity'] == 'sentence'


@pytest.mark.parametrize('envelope', ['both', 'top', 'nested'])
def test_complete_cumulative_hypotheses_with_new_ids(case, envelope):
    args, post, _ = case
    first = packet('开。')
    second = packet('开炮！', sid=2)
    second['output']['sentence'].update(end_time=800, words=[
        dict(text='开', punctuation='', begin_time=100, end_time=400, fixed=True),
        dict(text='炮', punctuation='！', begin_time=450, end_time=800, fixed=True)])
    for row in (first, second):
        if envelope in ('top', 'both'):
            row.update(row['output'])
        if envelope == 'top':
            row.pop('output')
    post.return_value = reply(b''.join(b'data:' + json.dumps(row).encode() + b'\n\n' for row in (first, second)))
    result = flash.transcribe(**args)
    assert result['raw'] == [first, second]
    assert result['text'] == '开炮！'
    assert [w['text'] for w in result['words']] == ['开', '炮！']
    assert result['timing_granularity'] == 'word'
    assert post.call_args.kwargs['timeout'][0] == 65


@pytest.mark.parametrize('invalid_index', [0, 1, 2])
def test_zero_duration_does_not_discard_other_words(case, invalid_index):
    args, post, _ = case
    frame = packet('我我我。')
    words = [dict(text='我', punctuation='。' if i == 2 else '', begin_time=100 + 100*i,
                  end_time=200 + 100*i, fixed=True) for i in range(3)]
    words[invalid_index]['end_time'] = words[invalid_index]['begin_time']
    frame['output']['sentence']['words'] = words
    post.return_value = reply(frame)
    result = flash.transcribe(**args)
    assert result['raw'] == frame
    assert result['text'] == ''.join(w['text'] for w in result['words']) == '我我我。'
    assert [(w['start'], w['end']) for w in result['words']] == [
        (w['begin_time']/1000, w['end_time']/1000) for i, w in enumerate(words) if i != invalid_index]
    assert result['word_timing_issues'] == [dict(sentence_id=1, word_index=invalid_index, reason='invalid')]
