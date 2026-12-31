"""One "？" without a length must not cost a whole paid answer (2026-12-31).

microsoft/mai-transcribe-2.5 through OpenRouter answered HTTP 200 with
``{"id": 17, "start": 78.883, "end": 78.883, "text": "？", "speaker": 2}`` among its sentences.
The answer was refused, and the window said the connection had been lost.
"""
from copy import deepcopy
import io
import json

import numpy as np
import pytest

from twobyteasr.recognition import asr
from twobyteasr.recognition.asr_request_budget import ResponseUnusable, SubmissionUncertain
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context

ENDPOINT = dict(provider='openrouter_word', protocol='openrouter_verbose_json', model='microsoft/mai-transcribe-2.5',
                url='https://example.invalid/v1/audio/transcriptions', api_key='not-a-key')
CHUNK = dict(start=1000., end=1360.)


def spoken(index, text, start, end, speaker):
    """One sentence with a word per character, as MAI returns Chinese."""
    marks = [c for c in text if c in '？。，']
    chars = [c for c in text if c not in '？。，']
    step = (end - start) / len(chars)
    words = [dict(word=c, start=round(start + i * step, 3), end=round(start + (i + 1) * step, 3), speaker=speaker)
             for i, c in enumerate(chars)]
    return (dict(id=index, start=start, end=end, text=text, speaker=speaker),
            words + [dict(word=c, start=end, end=end, speaker=speaker) for c in marks])


def chunk3():
    """The shape of the user's fourth part: 18 sentences and then the "？" on its own, then more speech."""
    segments, words = [], []
    for i in range(17):
        segment, own = spoken(i, '这一句是测试', 4.6 * i, 4.6 * i + 4, i % 3)
        segments.append(segment)
        words += own
    segments[16].update(end=78.883, speaker=2)
    for word in words[-6:]:
        word['speaker'] = 2
    segments.append({"id": 17, "start": 78.883, "end": 78.883, "text": "？", "speaker": 2})
    words.append(dict(word='？', start=78.883, end=78.883, speaker=2))
    for i, text in ((18, '后面还有话。'), (19, '到这里结束')):
        segment, own = spoken(i, text, 5. * i, 5. * i + 3, 1)
        segments.append(segment)
        words += own
    return dict(task='transcribe', duration=360., text=''.join(s['text'] for s in segments),
                segments=segments, words=words, usage=dict(seconds=360))


def test_a_sentence_that_is_only_a_mark_joins_the_sentence_it_closes():
    payload = chunk3()
    before = deepcopy(payload)
    segments = asr._extract_transcription_segments(payload)
    assert payload == before
    assert len(segments) == 19 and all(s['start'] < s['end'] for s in segments)
    assert segments[16]['transcript_text'] == '这一句是测试？' and segments[16]['end'] == 78.883
    assert segments[17]['transcript_text'] == '后面还有话。'
    assert ''.join(s['transcript_text'] for s in segments) == payload['text']


def test_the_whole_answer_becomes_subtitles_with_measured_times_only():
    payload = chunk3()
    answer = asr._transcription_answer(payload, 'openrouter_verbose_json', 360.)
    rows = asr._api_transcription_rows(answer, CHUNK)
    assert answer['text'] == payload['text'] and ''.join(r['text'] for r in rows) == payload['text']
    closed = rows[16]
    assert closed['text'].endswith('？') and closed['speaker'] == 'S02'
    assert closed['end'] == pytest.approx(1077.6) and closed['timing_precision'] == 'word'      # its last word, not the mark
    assert all(t['end'] > t['start'] and t['text'] not in '？。' for r in rows for t in r['tokens'])


@pytest.mark.parametrize('text', ['啊', '0', 'A', '%', '好？', '？好', '15', ' '])
def test_a_word_without_a_length_is_still_refused(text):
    payload = dict(text='前' + text, segments=[dict(start=0, end=1, text='前'), dict(start=1, end=1, text=text)])
    with pytest.raises(ValueError, match=r'segments\[1\]'):
        asr._extract_transcription_segments(payload)


@pytest.mark.parametrize('clock', [dict(start=True, end=True), dict(start='1', end='1'), dict(start=-1, end=-1),
                                   dict(start=float('inf'), end=float('inf')), dict(start=float('nan'), end=float('nan')),
                                   dict(start=1.2, end=1), dict(start=None, end=None)])
def test_a_broken_clock_is_not_a_mark(clock):
    with pytest.raises(ValueError, match=r'segments\[1\]'):
        asr._extract_transcription_segments(
            dict(text='前？', segments=[dict(start=0, end=1, text='前'), dict(clock, text='？')]))


@pytest.mark.parametrize('case', ['another speaker', 'far away', 'already closed', 'first', 'speaker unknown'])
def test_where_a_mark_may_go(case):
    first = dict(start=0, end=1, text='真的。' if case == 'already closed' else '真的', speaker=1)
    mark = dict(start=9. if case == 'far away' else 1., end=9. if case == 'far away' else 1., text='？',
                speaker=2 if case == 'another speaker' else None if case == 'speaker unknown' else 1)
    last = dict(start=10, end=11, text='对', speaker=1)
    rows = asr._extract_transcription_segments(dict(segments=[mark, first, last] if case == 'first' else [first, mark, last]))
    assert [r['transcript_text'] for r in rows] == ['真的？' if case == 'speaker unknown' else first['text'], '对']
    assert [(r['start'], r['end']) for r in rows] == [(0, 1), (10, 11)]


def test_only_a_mark_is_silence_not_an_error():
    answer = asr._transcription_answer(dict(text='？', segments=[dict(start=2., end=2., text='？')]),
                                       'openrouter_verbose_json', 5.)
    assert answer == dict(text='？', segments=[], words=[])
    assert asr._api_transcription_rows(answer, CHUNK) == []


@pytest.mark.parametrize('channel', ['azure', 'gateway'])
@pytest.mark.parametrize('text,accepted', [('？', True), ('好', False)])
def test_the_other_mai_channels_follow_the_same_rule(channel, text, accepted):
    if channel == 'azure':
        protocol = 'azure_speech_transcribe'
        payload = dict(combinedPhrases=[dict(text='真的' + text)], phrases=[
            dict(offsetMilliseconds=0, durationMilliseconds=800, text='真的', speaker=1, words=[
                dict(text='真的', offsetMilliseconds=0, durationMilliseconds=800),
                dict(text=text, offsetMilliseconds=800, durationMilliseconds=0)]),
            dict(offsetMilliseconds=800, durationMilliseconds=0, text=text, speaker=1)])
    else:
        protocol = 'vercel_gateway_transcription'
        payload = dict(text='真的' + text, segments=[dict(startSecond=0, endSecond=.8, text='真的'),
                                                   dict(startSecond=.8, endSecond=.8, text=text)],
                       words=[dict(startSecond=0, endSecond=.8, text='真的'), dict(startSecond=.8, endSecond=.8, text=text)])
    if not accepted:
        with pytest.raises(ValueError):
            asr._transcription_answer(payload, protocol, 5.)
        return
    row, = asr._api_transcription_rows(asr._transcription_answer(payload, protocol, 5.), CHUNK)
    assert row['text'] == '真的？' and [t['text'] for t in row['tokens']] == ['真的']


# ---- An answer that arrived is not a lost connection, and is not paid for twice ----

class Reply:
    status_code, reason, headers = 200, 'OK', {}

    def __init__(self, payload):
        self.payload, self.text = payload, json.dumps(payload)
        self.content = self.text.encode()

    def json(self):
        return self.payload


@pytest.fixture
def service(tmp_path, monkeypatch):
    """The real request path up to the socket: chunks, paid receipts and evidence on disk."""
    from twobyteasr.providers import cloud_http_post
    sent = []

    def post(*args, budget=None, check=None, timeout=None, **kwargs):
        sent.append(kwargs)
        value = service.answers[min(len(sent) - 1, len(service.answers) - 1)]
        if isinstance(value, Exception):
            raise value
        return Reply(value)
    monkeypatch.setattr(cloud_http_post, 'post', post)
    monkeypatch.setattr(asr, 'CLOUD_BATCH_WORKERS', 1)
    chunks = [dict(start=i * 5, end=i * 5 + 5, audio=(np.full(80000, (i + 1) / 10., dtype=np.float32), 16000))
              for i in range(2)]

    def run(**extra):
        with activate_runtime_context(RuntimeContext(requested_language='zh')):
            return asr._transcribe_qwen_api('none.wav', chunks, _context='',
                                            _endpoint=dict(ENDPOINT, audit_root=str(tmp_path / 'audit'), **extra))
    service.sent, service.run, service.root = sent, run, tmp_path / 'audit'
    return service


def good(text='前面'):
    return dict(text=text, segments=[dict(start=0., end=1., text=text, speaker=1)], words=[])


def marked():
    return dict(text='真的？', segments=[dict(start=0., end=1., text='真的', speaker=1),
                                       dict(start=1., end=1., text='？', speaker=1)], words=[])


def unreadable():
    return dict(text='真的好', segments=[dict(start=0., end=1., text='真的'), dict(start=1., end=1., text='好')], words=[])


def test_the_mark_no_longer_stops_the_recording(service):
    service.answers = [good(), marked()]
    assert [r['text'] for r in service.run()] == ['前面', '真的？'] and len(service.sent) == 2


def test_an_unreadable_answer_is_reported_as_one_and_not_sent_again(service):
    service.answers = [good(), unreadable()]
    for _ in range(2):
        with pytest.raises(ResponseUnusable) as error:
            service.run()
        assert error.value.category == 'response_unusable' and isinstance(error.value, SubmissionUncertain)
        assert '分片 2/2' in error.value.remote_detail and 'segments[1]' in error.value.remote_detail
        assert '真的' not in str(error.value) and 'not-a-key' not in str(error.value)
        assert len(service.sent) == 2
    service.answers = [good()]
    assert len(service.run(_restart_terminal=True)) == 2 and len(service.sent) == 3   # the user's own yes sends that part


def test_the_answer_an_older_version_refused_is_read_without_paying_again(service, monkeypatch):
    """The user's own case: the paid answer is on disk, its receipt still says it was only sent."""
    service.answers = [good(), marked()]
    with monkeypatch.context() as old:
        old.setattr(asr, '_point_mark', lambda *_: None)
        with pytest.raises(ResponseUnusable):
            service.run()
    hold, = service.root.rglob('*.hold')
    entry = json.loads(hold.read_text('utf8'))
    assert entry.pop('request') == 'chunk1' and entry['state'] == 'dispatching'
    stamp = hold.stat()
    hold.write_text(json.dumps(entry), 'utf8')                                     # as 1.3.3 wrote it
    import os
    os.utime(hold, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert [r['text'] for r in service.run()] == ['前面', '真的？'] and len(service.sent) == 2
    assert not list(service.root.rglob('*.hold'))
    assert len(service.run()) == 2 and len(service.sent) == 2


def test_an_answer_of_another_run_is_not_taken_for_a_lost_one(service):
    import requests
    service.answers = [good(), requests.ConnectionError('gone')]
    with pytest.raises(SubmissionUncertain) as error:
        service.run()
    assert error.value.category == 'submission_uncertain' and not isinstance(error.value, ResponseUnusable)
    service.answers = [good('别的')]
    assert len(service.run(style='verbatim')) == 2                                 # its replies have the same names
    count = len(service.sent)
    with pytest.raises(SubmissionUncertain) as error:
        service.run()
    assert error.value.category == 'submission_uncertain' and len(service.sent) == count


@pytest.mark.parametrize('error,lost', [(ResponseUnusable('ASR segments[17]: invalid or missing start/end', '分片 4/9'), False),
                                        (SubmissionUncertain('传输中断'), True)])
def test_the_window_says_which_of_the_two_it_was(monkeypatch, capsys, error, lost):
    from twobyteasr.providers import cloud_api_worker as worker

    def fail(_request):
        raise error
    monkeypatch.setattr(worker, '_ensure_stdio', lambda: None)
    monkeypatch.setattr(worker.sys, 'stdin', io.StringIO('{}'))
    monkeypatch.setattr(worker, 'run', fail)
    assert worker.main() == 1
    problem = worker.failure_from_text(capsys.readouterr().err)
    assert problem['resubmit'] is True and problem['category'] == 'resubmit_needed'   # never sent again by itself
    assert ('连线中断' in problem['message']) == lost and ('不是断线' in problem['message']) != lost
    assert ('分片 4/9' in problem['message']) != lost and problem['code'] == error.category
