"""Offline replay of the Beijing Qwen Audio 4 empty-window refusal (request ID removed)."""
import numpy as np
import pytest

from twobyteasr.providers import network_policy, qwen4_asr
from twobyteasr.providers.cloud_asr_jobs import transcribe_chunks
from twobyteasr.providers.qwen31_asr import ASRProtocolError, _flash_http_error

SILENCE = b'data:{"code":"CLIENT_ERROR","message":"ASR_RESPONSE_HAVE_NO_WORDS"}\n\n'


class Refusal:
    headers = {'Content-Type': 'text/event-stream; charset=utf-8'}

    def __init__(self, body, status=400):
        self.body = body
        self.status_code = status

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def iter_content(self, _size):
        yield self.body[:3]
        yield self.body[3:]


@pytest.mark.parametrize('event', [SILENCE, SILENCE + b'data: [DONE]\n\n', b'event: error\r\n' + SILENCE.replace(b'\n', b'\r\n')])
def test_empty_sse_chunk_preserves_offset_and_is_never_resubmitted(event, tmp_path, monkeypatch):
    sent = []

    def dispatch(*_args, **_kwargs):
        sent.append(True)
        return Refusal(event)

    monkeypatch.setattr(network_policy, 'post', dispatch)
    audio = np.zeros(17 * 16000, dtype=np.float32)
    config = dict(provider=qwen4_asr.PROVIDER, model=qwen4_asr.MODEL, protocol='dashscope_asr_flash',
                  speaker_source='native', filetrans_diarize=True, api_key='offline',
                  url=qwen4_asr.starting_url(qwen4_asr.SITE_HOSTS['cn']))
    for _ in range(2):
        rows = transcribe_chunks(audio, config, tmp_path)
        assert len(rows) == 1
        assert (rows[0]['start'], rows[0]['end'], rows[0]['text']) == (0., 17., '')
        assert rows[0]['cloud_gap']['reason'] == 'provider_no_words'
    assert len(sent) == 1


@pytest.mark.parametrize('body,status', [
    (SILENCE.rstrip(), 400),
    (SILENCE + b'data:{"message":"conflict"}\n\n', 400),
    (SILENCE + b'x' * 16384, 400),
    (SILENCE, 503),
    (SILENCE, 429),
    (SILENCE.replace(b'CLIENT_ERROR', b'InvalidParameter'), 400),
    (SILENCE.replace(b'ASR_RESPONSE_HAVE_NO_WORDS', b'NOT_NO_VALID_FRAGMENT'), 400),
    (b'data:{"code":"InvalidApiKey","message":"authentication failed"}\n\n', 401),
])
def test_truncated_ambiguous_or_server_errors_are_not_silence(body, status):
    error = _flash_http_error(Refusal(body, status), {'api_key': 'offline'})
    assert isinstance(error, ASRProtocolError)
    assert qwen4_asr.unanswered(error) is None
    if status == 503:
        assert error.category == 'submission_uncertain' and not error.retryable


def test_content_review_takes_priority_over_quoted_silence_marker():
    blocked = Refusal(SILENCE.replace(b'CLIENT_ERROR', b'DataInspectionFailed'))
    assert 'content_blocked' in qwen4_asr.unanswered(_flash_http_error(blocked, {'api_key': 'offline'}))
    empty = ASRProtocolError('no speech', 'SUCCESS_WITH_NO_VALID_FRAGMENT')
    assert 'no_words' in qwen4_asr.unanswered(empty)


@pytest.mark.parametrize('ordering', ['done-first', 'multiple-done'])
def test_uncertain_service_errors_never_grant_permission_to_resend(ordering, tmp_path, monkeypatch):
    done = b'data: [DONE]\n\n'
    rejection = b'data: {"request_accepted":false,"code":"busy"}\n\n'
    body = done + rejection if ordering == 'done-first' else rejection + done + done
    attempts = []

    def send(*_a, **_k):
        attempts.append(True)
        return Refusal(body, 503)

    monkeypatch.setattr(network_policy, 'post', send)
    config = dict(provider=qwen4_asr.PROVIDER, model=qwen4_asr.MODEL, protocol='dashscope_asr_flash',
                  api_key='offline', url=qwen4_asr.starting_url(qwen4_asr.SITE_HOSTS['cn']))
    for _ in range(2):
        with pytest.raises(ASRProtocolError) as failure:
            transcribe_chunks(np.zeros(16000, np.float32), config, tmp_path)
        assert failure.value.category == 'submission_uncertain'
    assert len(attempts) == 1
