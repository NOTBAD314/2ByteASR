"""Recordings longer than one request, and paid results with a flaw in them (2026-12-31).

A 10 h 46 min stream was refused with speakers on (2 hours at most) and, with speakers off, uploaded as 1183 MB of
WAV, recognized, paid for and then thrown away because one word had no text. No remote requests here; the limits are
scaled down so that seconds stand for hours.
"""
import json
import random
import threading
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from tests.test_native_asr_backends import FILETRANS, Response
from twobyteasr.providers import cloud_asr_jobs as jobs, qwen31_asr, upload_sound
from twobyteasr.providers.filetrans_result import validate_filetrans_result
from twobyteasr.providers.qwen31_asr import ASRProtocolError, QWEN3_FILETRANS
from twobyteasr.recognition.asr import _api_transcription_rows, _filetrans_task_rows

URL = 'https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription'
RESULTS = 'https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/'
SR = 16000


def endpoint(**extra):
    return dict(dict(model=FILETRANS, provider='qwen31_filetrans', protocol='dashscope_filetrans', url=URL,
                     api_key='key', speaker_source='native'), **extra)


class Storage:
    """Keeps what was uploaded; ``space`` is the largest file it takes."""
    def __init__(self, space=None):
        self.files, self.deleted, self.running, self.most = {}, [], 0, 0
        self.lock = threading.Lock()
        if space:
            self.max_upload_bytes = lambda: space

    def upload_audio(self, payload, extension):
        with self.lock:
            self.running += 1
            self.most = max(self.most, self.running)
            key = f'owned/{len(self.files)}.{extension}'
            self.files[key] = payload
        with self.lock:
            self.running -= 1
        return SimpleNamespace(key=key)

    def create_download_url(self, key, **_kw):
        return 'https://bucket.example.com/' + key + '?secret=signature'

    def verify_download_url(self, _url):
        pass

    def delete_object(self, key, **_kw):
        self.deleted.append(key)


class Service:
    """Answers each file with one sentence that says how long it is; ``fail(n)`` decides about the nth submission."""
    def __init__(self, storage, fail=lambda n: None, silent=()):
        self.storage, self.fail, self.silent = storage, fail, silent
        self.posts, self.tasks, self.polls = [], {}, []
        self.lock = threading.Lock()

    def post(self, url, **kw):
        if url.endswith('/cancel'):
            return Response({}, 400)
        key = kw['json']['input']['file_urls'][0].split('.com/')[1].split('?')[0]
        with self.lock:
            self.posts.append(key)
            number = len(self.posts)
        refusal = self.fail(number)
        if isinstance(refusal, Exception):
            raise refusal
        if refusal:
            return Response({'code': refusal[1], 'message': 'no'}, refusal[0])
        self.tasks[f'task{number}'] = (number, (len(self.storage.files[key]) - 44) // 2 * 1000 // SR)
        return Response({'output': {'task_id': f'task{number}', 'task_status': 'PENDING'}})

    def get(self, url, **_kw):
        if '/tasks/' in url:
            task = url.rsplit('/', 1)[1]
            self.polls.append(task)
            if self.tasks[task][0] in self.silent:
                return Response({'output': {'task_id': task, 'task_status': 'FAILED', 'results': [
                    {'subtask_status': 'FAILED', 'code': 'SUCCESS_WITH_NO_VALID_FRAGMENT', 'message': 'no speech'}]}})
            return Response({'output': {'task_id': task, 'task_status': 'SUCCEEDED', 'results': [
                {'subtask_status': 'SUCCEEDED', 'transcription_url': RESULTS + task}]}})
        number, length = self.tasks[url.rsplit('/', 1)[1]]
        return Response({'transcripts': [{'channel_id': 0, 'sentences': [
            {'begin_time': 100, 'end_time': length, 'text': f'第{number}段', 'speaker_id': 0, 'sentence_id': 1,
             'words': [{'begin_time': 100, 'end_time': 600, 'text': f'第{number}'},
                       {'begin_time': 600, 'end_time': length, 'text': '段'}]}]}]})


@pytest.fixture
def hours_are_seconds(monkeypatch):
    """Speakers: 20 s per file, without: 120 s."""
    small = {name: replace(spec, max_hours=120 / 3600, diarization_max_hours=20 / 3600)
             for name, spec in qwen31_asr.FILETRANS_MODELS.items()}
    monkeypatch.setattr(qwen31_asr, 'FILETRANS_MODELS', small)


def sound(seconds, quiet=()):
    audio = np.random.default_rng(1).uniform(-.3, .3, int(seconds * SR)).astype(np.float32)
    for start in quiet:
        audio[int(start * SR):int((start + 1) * SR)] = 0
    return audio


def recognize(audio, tmp_path, storage, service, **kw):
    options = dict(client=service, sleep=lambda _s: None)
    options.update(kw)
    return jobs.filetrans(audio, options.pop('endpoint', endpoint()), tmp_path, storage, **options)


def plan(tmp_path):
    return [(p['start'], p['end']) for p in json.loads(next(tmp_path.rglob('plan.json')).read_text('utf8'))['requests']]


# ---- Splitting ----

def test_a_long_recording_is_cut_at_quiet_places_and_put_back_on_its_own_clock(tmp_path, hours_are_seconds):
    audio = sound(50, quiet=(17, 33))
    storage, seen = Storage(), []
    service = Service(storage)
    rows = recognize(audio, tmp_path, storage, service, on_rows=lambda i, n, r: seen.append((i, n, len(r))))
    parts = plan(tmp_path)
    assert parts[0][0] == 0 and parts[-1][1] == len(audio) and all(a[1] == b[0] for a, b in zip(parts, parts[1:]))
    assert all(b - a <= 20 * SR for a, b in parts) and len(parts) == 3
    assert [round(edge / SR, 1) for _, edge in parts[:-1]] == [17.5, 33.5]          # in the middle of each silence
    assert len(service.posts) == 3 and sorted(seen) == [(0, 3, 1), (1, 3, 1), (2, 3, 1)]
    for (start, end), row in zip(parts, rows):
        assert row['start'] == pytest.approx(start / SR + .1) and row['end'] == pytest.approx(end / SR, abs=.002)
        assert [t['start'] for t in row['tokens']] == pytest.approx([start / SR + .1, start / SR + .6])
    assert len(storage.deleted) == 3 and storage.most == 1


def test_the_same_label_in_two_parts_is_not_the_same_person(tmp_path, hours_are_seconds):
    from twobyteasr.recognition.speaker_diarization import has_native_speakers
    storage = Storage()
    rows = recognize(sound(50), tmp_path, storage, Service(storage))
    assert [row['speaker'] for row in rows] == ['R001_S01', 'R002_S01', 'R003_S01'] or \
        [row['speaker'].split('_')[0] for row in rows] == ['R001', 'R002', 'R003']
    assert len({row['speaker'] for row in rows}) == 3
    assert [row['speaker_evidence']['request_index'] for row in rows] == [0, 1, 2]
    assert not has_native_speakers(rows)                                            # so the voices are compared
    scope = json.loads(next(tmp_path.rglob('speaker-scope.json')).read_text('utf8'))
    assert scope['requests'] == 3 and scope['cross_request_identity'] == 'unconfirmed'


@pytest.mark.parametrize('seconds,extra', [(20, {}), (19, {}), (110, dict(filetrans_diarize=False)),
                                           (110, dict(speaker_source='single')), (110, dict(model=QWEN3_FILETRANS))])
def test_what_one_request_takes_stays_one_request_in_the_same_folder(tmp_path, hours_are_seconds, monkeypatch,
                                                                     seconds, extra):
    calls = []
    monkeypatch.setattr(jobs, '_filetrans_owned', lambda audio, _e, root, *a, **k: calls.append((len(audio), root, k)) or [])
    recognize(sound(seconds), tmp_path, Storage(), None, endpoint=endpoint(**extra))
    (samples, root, options), = calls
    assert samples == seconds * SR and root.parent.name == 'native-asr-v1' and not options
    assert not list(tmp_path.rglob('plan.json'))


def test_without_speakers_the_12_hours_count(tmp_path, hours_are_seconds):
    storage = Storage()
    rows = recognize(sound(130), tmp_path, storage, Service(storage), endpoint=endpoint(filetrans_diarize=False))
    assert len(plan(tmp_path)) == 2 and ''.join(row['text'] for row in rows) == '第1段第2段'


def test_the_real_limits():
    spec = qwen31_asr.filetrans_spec(FILETRANS)
    assert jobs.filetrans_limit(spec, True) == 7200 and jobs.filetrans_limit(spec, False) == 43200
    assert jobs.filetrans_limit(replace(spec, max_hours=24), False) == pytest.approx(62500, abs=1)     # 2 GB of WAV
    assert jobs.worker_timeout(FILETRANS, 7000 * SR) == 9300
    assert jobs.worker_timeout(FILETRANS, 38777 * SR) == 2 * 9300


def test_the_reported_recording_length_fits_with_room_for_every_cut(tmp_path):
    silent = np.broadcast_to(np.float32(0), (int(38777.28 * SR),))                  # no memory behind it
    parts = jobs._filetrans_parts(silent, tmp_path, 7200, Storage())
    assert len(parts) == 6 and max(b - a for a, b in parts) <= 7200 * SR
    assert parts[0][0] == 0 and parts[-1][1] == len(silent) and all(a[1] == b[0] for a, b in zip(parts, parts[1:]))


@pytest.mark.parametrize('encoder', [True, False])
def test_the_providers_space_can_be_smaller_than_the_recognition(tmp_path, monkeypatch, encoder):
    monkeypatch.setattr(upload_sound, 'encoder', lambda: 'ffmpeg' if encoder else None)
    space = 100_000_000
    audio = np.broadcast_to(np.float32(0), (int(11 * 3600 * SR),))
    parts = jobs._filetrans_parts(audio, tmp_path, 43200, Storage(space))
    assert len(parts) > 1
    assert all(upload_sound.upload_bytes(b - a, compressed=encoder) <= space for a, b in parts)


# ---- Paying once ----

def test_a_failed_part_keeps_the_others_and_only_it_is_sent_again(tmp_path, hours_are_seconds):
    audio, storage = sound(50), Storage()
    first = Service(storage, fail=lambda n: (400, 'InvalidParameter') if n == 2 else None)
    with pytest.raises(ASRProtocolError, match='第 2 / 3 段'):
        recognize(audio, tmp_path, storage, first)
    assert len(first.posts) == 2 and len(first.tasks) == 1                          # nothing new after the refusal
    assert len(list(tmp_path.rglob('result.json'))) == 1                            # what was accepted was collected
    parts = plan(tmp_path)
    again = Service(storage)
    rows = recognize(audio, tmp_path, storage, again)
    assert len(again.posts) == 2 and len(rows) == 3 and plan(tmp_path) == parts
    quiet = Service(storage)
    assert recognize(audio, tmp_path, storage, quiet) == rows and not quiet.posts and not quiet.polls


def test_an_accepted_part_is_asked_for_not_sent_again(tmp_path, hours_are_seconds):
    audio, storage = sound(50), Storage()
    service = Service(storage)
    stop = []

    def check():
        if stop:
            raise RuntimeError('cancelled')

    def progress(state, *_a):
        if len(service.posts) == 3 and state in {'PROCESSING', 'PENDING', 'SUCCESS'}:
            stop.append(1)
    with pytest.raises(RuntimeError):
        recognize(audio, tmp_path, storage, service, check=check, progress=progress)
    accepted = len(service.posts)
    stop.clear()
    rows = recognize(audio, tmp_path, storage, service)
    assert accepted == 3 and len(service.posts) == 3 and len(rows) == 3


def test_a_part_that_may_have_been_accepted_stops_everything_until_the_user_confirms(tmp_path, hours_are_seconds):
    audio, storage = sound(50), Storage()
    with pytest.raises(OSError):
        recognize(audio, tmp_path, storage, Service(storage, fail=lambda n: OSError('lost') if n == 2 else None))
    uploads, service = len(storage.files), Service(storage)
    with pytest.raises(ASRProtocolError, match='第 2 / 3 段') as error:
        recognize(audio, tmp_path, storage, service)
    assert error.value.category == 'submission_uncertain'
    assert not service.posts and len(storage.files) == uploads                      # part 3 is not paid for either
    rows = recognize(audio, tmp_path, storage, service, restart_terminal=True)
    assert len(rows) == 3 and len(service.posts) == 2                               # 2 again, 3 for the first time


def test_a_refused_key_ends_it_at_the_first_part(tmp_path, hours_are_seconds):
    storage = Storage()
    service = Service(storage, fail=lambda n: (401, 'InvalidApiKey'))
    with pytest.raises(ASRProtocolError) as error:
        recognize(sound(50), tmp_path, storage, service)
    assert len(service.posts) == 1 and len(storage.files) == 1 and error.value.problem.category == 'key'


def test_two_hours_without_speech_do_not_end_a_long_stream(tmp_path, hours_are_seconds):
    audio, storage = sound(50), Storage()
    service = Service(storage, silent={2})
    rows = recognize(audio, tmp_path, storage, service)
    gap, = [row for row in rows if row.get('cloud_gap')]
    start, end = plan(tmp_path)[1]
    assert gap['cloud_gap']['reason'] == 'provider_no_words' and (gap['start'], gap['end']) == (start / SR, end / SR)
    assert len(rows) == 3 and len(service.posts) == 3
    for restart in (False, True):                                                   # and is not paid for again
        assert recognize(audio, tmp_path, storage, service, restart_terminal=restart) == rows
    assert len(service.posts) == 3


def test_a_lost_plan_never_makes_other_cuts_beside_paid_parts(tmp_path, hours_are_seconds, monkeypatch):
    audio, storage = sound(50), Storage()
    service = Service(storage)
    rows = recognize(audio, tmp_path, storage, service)
    path = next(tmp_path.rglob('plan.json'))
    path.write_text('{"requests": [', 'utf8')
    assert recognize(audio, tmp_path, storage, service) == rows                     # the same cuts are found again
    path.unlink()
    monkeypatch.setattr(jobs, '_longest_part', lambda limit: limit / 2)
    with pytest.raises(ASRProtocolError) as error:
        recognize(audio, tmp_path, storage, service)
    assert error.value.category == 'submission_uncertain' and len(service.posts) == 3


def test_the_card_gets_one_picture_of_all_parts(tmp_path, hours_are_seconds):
    from twobyteasr.app.progress_model import cloud_job_phase
    storage, seen = Storage(), []
    recognize(sound(50), tmp_path, storage, Service(storage), progress=lambda *a: seen.append(a))
    assert all(total == 3 for state, _done, total, *_ in seen if state != 'upload_bytes')
    assert all(cloud_job_phase(dict(state=state)) for state, *_ in seen if state != 'upload_bytes')
    waits = [details for state, _d, _t, details in seen if state == 'PROCESSING' or state == 'PENDING']
    assert all('request_audio_seconds' in d for d in waits if d.get('active_requests'))


# ---- A paid result with a flaw ----

def result(*sentences):
    return {'transcripts': [{'channel_id': 0, 'sentences': [dict(sentence) for sentence in sentences]}]}


def read(payload, duration=10.):
    repairs = validate_filetrans_result(payload, duration)
    return _api_transcription_rows(dict(_filetrans_task_rows(payload, duration), timestamp_source='qwen31_native'),
                                   dict(start=0, end=duration)), repairs


def word(text, start, end, **extra):
    return dict(text=text, begin_time=start, end_time=end, **extra)


@pytest.mark.parametrize('bad', [word('', 0, 100), word('', 0, 100, punctuation=''), word(None, 0, 100, punctuation=None),
                                 word(' ', 0, 100), dict(begin_time=0, end_time=100), word('', 0, 0, punctuation='')])
def test_a_word_without_text_does_not_end_a_paid_recording(bad):
    rows, repairs = read(result(dict(begin_time=0, end_time=1000, text='你好。', words=[
        bad, word('你', 100, 500), word('好', 500, 900, punctuation='。')])))
    assert [row['text'] for row in rows] == ['你好。'] and repairs['blank_words'] == 1
    assert [token['text'] for token in rows[0]['tokens']] == ['你', '好']           # the others keep their clocks


@pytest.mark.parametrize('bad', [word('你', None, 100), word('你', 'x', 100), word('你', float('nan'), 100), word(7, 0, 100),
                                 word('你', 400, 100), word('你', 0, 100, punctuation=['。'])])
def test_a_word_without_a_usable_clock_is_no_evidence_and_no_loss(bad):
    rows, repairs = read(result(dict(begin_time=0, end_time=1000, text='你好。', words=[bad, word('好', 500, 900)])))
    assert [row['text'] for row in rows] == ['你好。'] and repairs['discarded'] == 1
    assert not rows[0].get('tokens') and rows[0]['timing_precision'] == 'segment'


def test_a_word_of_no_length_joins_the_one_it_touches():
    rows, repairs = read(result(dict(begin_time=0, end_time=2000, text='你好啊，吗', words=[
        word('你', 100, 500), word('好', 500, 500), word('啊', 900, 1200), word('，', 1200, 1200), word('吗', 1300, 1600)])))
    assert repairs['joined_words'] == 1 and rows[0]['text'] == '你好啊，吗'
    assert [(token['text'], token['start'], token['end']) for token in rows[0]['tokens']] == [
        ('你好', .1, .5), ('啊', .9, 1.2), ('吗', 1.3, 1.6)]


def test_sentences_with_nothing_or_no_length():
    rows, repairs = read(result(
        dict(begin_time=0, end_time=1000, text='前', words=None),
        dict(begin_time=1000, end_time=1500, text='', words=[]),
        dict(begin_time=1500, end_time=2000, text=None, words=[word('中', 1500, 1900, punctuation='，')]),
        dict(begin_time=3000, end_time=3000, text='点'),
        dict(begin_time=3200, end_time=4000, text='后'),
        dict(begin_time=4000, end_time=4000, text='？'),
        dict(begin_time=10000, end_time=10000, text='尾')))
    assert ''.join(row['text'] for row in rows) == '前中，点后？尾'
    assert all(row['end'] > row['start'] for row in rows) and rows[-1]['end'] <= 10
    point = next(row for row in rows if row['text'] == '点')
    assert (point['start'], point['end']) == (3., 3.2) and point['timing_precision'] == 'request'
    assert repairs['empty_sentences'] == 1 and repairs['sentences_from_words'] == 1 and repairs['unmeasured_sentences'] == 2


@pytest.mark.parametrize('payload', [
    {}, {'transcripts': {}}, {'transcripts': [3]}, {'transcripts': [{'sentences': 'x'}]}, result() | {'transcripts': [{'text': '有字'}]},
    result(dict(begin_time=0, end_time=1000, text=5)), result(dict(begin_time=900, end_time=100, text='反')),
    result(dict(begin_time=0, end_time=60000, text='别的录音')), result(dict(begin_time=None, end_time=1, text='无')),
    result(dict(begin_time=0, end_time=1000, text=None), dict(begin_time=1000, end_time=2000))])
def test_what_is_not_this_recordings_transcript_is_still_refused(payload):
    with pytest.raises(ASRProtocolError):
        validate_filetrans_result(payload, 10.)


def test_no_mixture_of_flaws_loses_a_character_or_the_job():
    """Ten thousand sentences with every flaw that was seen or can be written in this format."""
    dice = random.Random(20261231)
    flaws = [lambda w: w.update(text=''), lambda w: w.update(text=None), lambda w: w.update(punctuation=None),
             lambda w: w.update(end_time=w['begin_time']), lambda w: w.update(begin_time=None), lambda w: w.pop('end_time'),
             lambda w: w.update(begin_time=w['end_time'] + 50), lambda w: w.update(speaker_id=''), lambda w: w.update(speaker_id=1),
             lambda w: w.update(begin_time=-500), lambda w: w.update(end_time=w['end_time'] + 9000), lambda w: w.update(text=3)]
    clock, sentences = 0, []
    for number in range(10000):
        text = ''.join(dice.choice('你好啊我们今天去玩吧abc123') for _ in range(dice.randint(1, 12)))
        step = dice.choice((0, 40, 200))
        words = [word(char, clock + i * step, clock + (i + 1) * step) for i, char in enumerate(text)]
        sentence = dict(begin_time=clock, end_time=clock + len(text) * step, text=text + dice.choice('。，？ '),
                        words=words, speaker_id=dice.choice((0, 1, None, '')), sentence_id=dice.choice((number, None)))
        for item in words:
            if dice.random() < .3:
                dice.choice(flaws)(item)
        if dice.random() < .05:
            words.append(word('', clock, clock))
        clock = sentence['end_time'] + dice.choice((0, 0, 300))
        sentences.append(sentence)
    expected = ''.join(''.join(s['text'].split()) for s in sentences)
    duration = clock / 1000 + 1
    rows, repairs = read(result(*sentences), duration)
    assert ''.join(''.join(row['text'].split()) for row in rows) == expected
    assert all(0 <= row['start'] < row['end'] <= duration for row in rows)
    assert all(row['start'] <= t['start'] <= t['end'] <= row['end'] for row in rows for t in row.get('tokens', ()))
    assert repairs['blank_words'] and repairs['joined_words'] and repairs['discarded']


def test_the_paid_result_already_on_the_users_disk_is_read_without_paying_again(tmp_path):
    """The job of the report: uploaded, recognized, saved, and refused by the program before this change."""
    audio = sound(4)
    root = jobs.job_root(audio, endpoint(filetrans_diarize=False), tmp_path)
    jobs.save(root / 'task.json', dict(status='SUCCEEDED', task_id='paid', object_key='asr-temp/x.wav'))
    jobs.save_native_result(root / 'result.json', result(dict(begin_time=0, end_time=3000, text='你好。', words=[
        word('', 0, 100, punctuation=''), word('你', 100, 500), word('好', 500, 900)])), 'paid')
    storage = Storage()
    service = Service(storage)
    rows = recognize(audio, tmp_path, storage, service, endpoint=endpoint(filetrans_diarize=False))
    assert [row['text'] for row in rows] == ['你好。'] and not storage.files and not service.posts and not service.polls


def test_a_saved_result_that_cannot_be_read_or_fetched_again_says_so_and_sends_nothing(tmp_path):
    audio = sound(4)
    root = jobs.job_root(audio, endpoint(), tmp_path)
    jobs.save(root / 'result.json', result(dict(begin_time=0, end_time=3000, text=5)))
    storage = Storage()
    service = Service(storage)
    with pytest.raises(ASRProtocolError) as error:
        recognize(audio, tmp_path, storage, service)
    assert error.value.problem.category == 'response_unusable' and '不会再次计费' in error.value.problem.action
    assert not storage.files and not service.posts and not service.polls


def test_an_unreadable_paid_result_is_not_called_a_refusal(tmp_path, monkeypatch, capsys):
    import io
    from twobyteasr.providers import cloud_api_worker as worker
    storage = Storage()
    service = Service(storage)
    monkeypatch.setattr(jobs, 'validate_filetrans_result', lambda *_a: (_ for _ in ()).throw(ValueError('odd entry')))
    monkeypatch.setattr(worker, '_ensure_stdio', lambda: None)
    monkeypatch.setattr(worker.sys, 'stdin', io.StringIO('{}'))
    monkeypatch.setattr(worker, 'run', lambda _r: recognize(sound(4), tmp_path, storage, service))
    assert worker.main() == 1
    problem = worker.failure_from_text(capsys.readouterr().err)
    assert problem['category'] == 'response_unusable' and problem['resubmit'] is False
    assert 'odd entry' in problem['message'] and '不是断线' in problem['message'] and '不会再次计费' in problem['action']
    assert list(tmp_path.rglob('result.json')) and len(service.posts) == 1


# ---- What is uploaded ----

def test_a_short_sound_stays_wav(tmp_path):
    data, extension = upload_sound.prepare(sound(5))
    assert extension == 'wav' and data[:4] == b'RIFF' and len(data) == 5 * SR * 2 + 44


@pytest.mark.parametrize('broken', ['missing', 'fails'])
def test_without_a_working_encoder_the_wav_goes_out(monkeypatch, tmp_path, broken):
    import sys
    monkeypatch.setattr(upload_sound, 'encoder', lambda: None if broken == 'missing' else sys.executable)
    data, extension = upload_sound.prepare(np.zeros(130 * SR, np.float32))
    assert extension == 'wav' and len(data) == 130 * SR * 2 + 44


def test_cancelling_ends_the_encoder():
    if not upload_sound.encoder():
        pytest.skip('no ffmpeg here')
    calls = []

    def check():
        calls.append(1)
        if len(calls) > 2:
            raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError, match='cancelled'):
        upload_sound.mp3(np.zeros(600 * SR, np.float32), check=check)


@pytest.mark.parametrize('decoder', [[], ['-flags2', '+skip_manual']], ids=['reads gapless info', 'ignores it'])
def test_the_compressed_sound_has_the_recordings_clock_in_every_decoder(tmp_path, decoder):
    import subprocess
    binary = upload_sound.encoder()
    if not binary:
        pytest.skip('no ffmpeg here')
    audio = np.zeros(200 * SR, np.float32)
    clicks = [5., 60., 150., 199.]
    tone = np.sin(np.arange(SR // 10) * 2 * np.pi * 440 / SR).astype(np.float32) * .8
    for at in clicks:
        audio[int(at * SR):int(at * SR) + len(tone)] = tone
    data, extension = upload_sound.prepare(audio)
    assert extension == 'mp3' and len(data) < len(audio) * 2 / 3.9
    assert abs(len(data) - upload_sound.upload_bytes(len(audio), compressed=True)) < 8192
    path = tmp_path / 'x.mp3'
    path.write_bytes(data)
    heard = np.frombuffer(subprocess.run([binary, '-v', 'error', *decoder, '-i', str(path), '-f', 's16le', '-ar', str(SR),
                                          '-ac', '1', '-'], capture_output=True, check=True).stdout, np.int16)
    assert abs(len(heard) - len(audio)) < SR // 20
    for at in clicks:
        around = heard[int(at * SR) - 4000:int(at * SR) + 6000].astype(float)
        best = np.correlate(around, tone, 'valid').argmax() - 4000
        assert abs(best) <= 8                                                       # half a millisecond
