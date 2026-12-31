"""A refused AI account costs the AI's work on a recording, never its captions.

2026-12-25. Several batches wait for the service at the same time. When it refused one of them
(wrong key, empty account), the others were told to stop, and a stopped request looked like the
user pressing cancel: the whole recording ended as cancelled, without one caption.
"""
import json
import threading
import time
from types import SimpleNamespace

import pytest

from tests.test_stage9_cache_and_budget import context  # noqa: F401
from tests.test_polish_task_budget import checked, cue
from twobyteasr.providers.ai_providers import AIProviderError
from twobyteasr.recognition.service import CancelledError
from twobyteasr.recognition.transcript_data import SpeechSegment
from twobyteasr.subtitle_rules import grouping, polishing
from twobyteasr.subtitle_rules.language_rules import language_scope


def refusal(status):
    error = AIProviderError(f'HTTP {status}: refused', category='request_rejected')
    error.status_code = status
    return error


class Service:
    """Every batch is waiting for its answer when the last one to arrive is refused."""

    def __init__(self, waiting, answer=None):
        self.waiting, self.answer, self.sent, self.stopped, self.lock = waiting, answer, 0, 0, threading.Lock()
        self.everyone_waits = threading.Event()

    def complete(self, messages, *, cancel_check, **kwargs):
        with self.lock:
            self.sent += 1
            last = self.sent == self.waiting
        if self.answer is not None:
            return self.answer(messages)
        if last:
            self.everyone_waits.set()
            raise self.refuse
        assert self.everyone_waits.wait(10), 'the batches did not wait together'
        until = time.monotonic() + 5
        while time.monotonic() < until:
            if cancel_check():                      # what the transport does with a request it is told to stop
                with self.lock:
                    self.stopped += 1
                raise AIProviderError('AI 请求已取消。', category='cancelled')
            time.sleep(.01)
        raise AssertionError('nobody stopped the waiting request')


@pytest.fixture
def step(context, monkeypatch):  # noqa: F811
    """(owner, use): ``use(service)`` answers the batches of both steps, four at a time."""
    _, owner, cache = context
    owner.job_id, owner.task_language = 'first', 'zh'
    monkeypatch.setattr('twobyteasr.providers.asr_provider_snapshot.task_provider_snapshot', lambda *_: owner.provider_snapshot)
    from twobyteasr.providers.provider_service import GLOBAL_PROVIDER_SERVICE
    monkeypatch.setattr(GLOBAL_PROVIDER_SERVICE, 'scheduling_capacity', lambda: {'effective_workers': 4, 'source': 'fixture'})
    # one line a request, so that several requests wait together
    monkeypatch.setattr('twobyteasr.providers.subtitle_request_policy.remote_subtitle_batch_limits', lambda *a, **k: (1, 3500))
    monkeypatch.setattr('twobyteasr.subtitle_rules.grouping_request.grouping_batch_limits', lambda *a, **k: (1, 3500, 'fixture'))
    for module in (polishing, grouping):
        monkeypatch.setattr(module, 'PARALLEL_CLOUD_BATCHES', True)
        monkeypatch.setattr(module, 'CLOUD_BATCH_WORKERS', 4)

    def use(service):
        monkeypatch.setattr('twobyteasr.providers.ai_providers.provider_for_stage', lambda *a, **k: service)
        monkeypatch.setattr(grouping, 'provider_for_stage', lambda *a, **k: service)
        return service
    with language_scope('zh'):
        yield owner, use, cache


def lines():
    return [cue(i, f'第{i}段普通解说') for i in range(1, 7)]


def speakers():
    text = '不同的是你们的钓饵是一颗微不足道的头颅而他的钓饵则是你们每个人的欲望'
    return [SpeechSegment(i, i * 10., i * 10. + 8., text, .9, [], speaker=f'S{i:02d}') for i in range(1, 7)]


@pytest.mark.parametrize('status', [400, 401, 402, 403, 404])
def test_proofreading_keeps_the_recognised_text(step, status):
    owner, use, _ = step
    service = use(Service(4))
    service.refuse = refusal(status)
    rows = lines()
    result = polishing.polish_subtitles(rows, '夹具')
    assert [row.text for row in result] == [row.text for row in rows]
    assert service.stopped == 3 and service.sent == 4                         # nothing is asked after the refusal
    assert set(owner.polishing_summary['failure_categories']) == {'request_rejected', 'configuration_error'}


@pytest.mark.parametrize('status', [401, 402])
def test_line_breaking_keeps_every_sentence(step, status):
    _, use, _ = step
    service = use(Service(4))
    service.refuse = refusal(status)
    rows = speakers()
    cues = grouping.group_subtitles(rows, use_ai=True)
    assert service.stopped == 3 and service.sent == 4
    for row in rows:
        assert ''.join(c.text for c in cues if c.speaker == row.speaker) == row.text


def test_the_stopped_batches_are_asked_again_by_the_next_recognition(step):
    owner, use, cache = step
    service = use(Service(4))
    service.refuse = refusal(401)
    polishing.polish_subtitles(lines(), '夹具', cache_context=cache)
    owner.job_id = 'second'
    mended = use(Service(99, answer=checked))
    polishing.polish_subtitles(lines(), '夹具', cache_context=cache)
    assert mended.sent == 6 and owner.polishing_summary['success_batches'] == 6
    owner.job_id = 'third'
    kept = use(Service(99, answer=checked))
    polishing.polish_subtitles(lines(), '夹具', cache_context=cache)
    assert kept.sent == 0


@pytest.mark.parametrize('refused_too', [False, True])
@pytest.mark.parametrize('stage', ['proofreading', 'line breaking'])
def test_the_user_can_still_cancel(step, stage, refused_too):
    owner, use, _ = step
    token = owner.cancellation_token = SimpleNamespace(is_cancelled=False)
    token.raise_if_cancelled = lambda: None
    service = use(Service(4))
    normal = service.complete

    class Refuse(AIProviderError):
        status_code = 401 if refused_too else 503

    def complete(messages, **kwargs):
        try:
            return normal(messages, **kwargs)
        finally:
            token.is_cancelled = True
    service.complete = complete
    service.refuse = Refuse('refused', category='request_rejected')
    with pytest.raises(CancelledError):
        if stage == 'proofreading':
            polishing.polish_subtitles(lines(), '夹具')
        else:
            grouping.group_subtitles(speakers(), use_ai=True)


@pytest.mark.parametrize('stage', ['proofreading', 'line breaking'])
def test_an_outdated_command_line_program_is_named_and_not_called_a_cancel(step, stage):
    _, use, _ = step
    service = use(Service(4))
    service.refuse = AIProviderError('CLI 版本过旧。', category='upgrade_required')
    with pytest.raises(AIProviderError) as caught:
        if stage == 'proofreading':
            polishing.polish_subtitles(lines(), '夹具')
        else:
            grouping.group_subtitles(speakers(), use_ai=True)
    assert caught.value.category == 'upgrade_required'


@pytest.mark.parametrize('when', ['before', 'while waiting'])
def test_a_second_look_at_the_breaks_keeps_the_first_answer(when):
    """The batch already has its answer; only the question about its weak lines is stopped."""
    from tests.test_grouping_ai_until_done import quality_of, snapshot
    from twobyteasr.subtitle_rules.grouping import GROUPING_SCHEMA
    from twobyteasr.subtitle_rules.grouping_quality_request import QualityRetryBudget, retry_quality_windows
    quality = quality_of('不同的是你们的钓饵是一颗微不足道的头颅而他的钓饵则是你们每个人的欲望')
    refused, asked = threading.Event(), []
    if when == 'before':
        refused.set()

    def complete(messages, *, cancel_check, **kwargs):
        asked.append(1)
        refused.set()
        assert cancel_check()
        raise AIProviderError('AI 请求已取消。', category='cancelled')

    def look(statuses, cancelled=False):
        return retry_quality_windows(quality, [quality.total], [quality.total], provider=SimpleNamespace(complete=complete),
            snapshot=snapshot(), schema=GROUPING_SCHEMA, budget=QualityRetryBudget(), record=lambda *a, **k: None,
            statuses=statuses, cancel_check=lambda: cancelled and refused.is_set(), refused=refused.is_set)
    statuses = {}
    assert look(statuses) == [quality.total]
    assert len(asked) == (when == 'while waiting') and set(statuses.values()) <= {'not_allocated', 'request_failed'}
    refused.clear()
    with pytest.raises((CancelledError, AIProviderError)):
        look({}, cancelled=True)


@pytest.mark.parametrize('language,text', [
    ('en', 'the quick brown fox jumps over the lazy dog and then it runs all the way back home before anyone can see it again'),
    ('ko', '오늘은 날씨가 정말 좋아서 친구들과 함께 공원에 가서 점심을 먹고 저녁까지 이야기를 나누었습니다'),
    ('th', 'วันนี้อากาศดีมาก')])
def test_other_languages_keep_their_text_after_a_refusal(step, language, text):
    _, use, _ = step
    service = use(Service(1))
    abort = threading.Event()
    abort.set()
    with language_scope(language):
        cues = grouping.call_grouping_api([SpeechSegment(1, 0., 12., text, .9, [])], abort_event=abort)
    assert ''.join(''.join(c.text for c in cues).split()) == ''.join(text.split())
    assert service.sent == 0
