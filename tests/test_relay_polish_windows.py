from copy import deepcopy

import json
from types import SimpleNamespace

import pytest
import subtitle_core  # Initialize the compatibility facade before importing polishing.
from tests.test_stage9_cache_and_budget import context
from twobyteasr.recognition.polish_input_windows import request_windows
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules.polishing import correction_batches


def test_unpunctuated_154_second_primary_splits_before_requests():
    tokens = [dict(text='抽卡保底'[i % 4], start=i*.5, end=i*.5+(.10 if i == 80 else .45))
              for i in range(308)]
    text = ''.join(t['text'] for t in tokens)
    segment = SpeechSegment(14, 0, 154, text, .9, [WordUnit(**t, probability=.9) for t in tokens])
    before = deepcopy(segment)
    short = SpeechSegment(15,154,155,'短句',.9,[])
    assert correction_batches([segment,short]) == [[segment],[short]]
    windows = request_windows(segment)
    assert len(windows) >= 3 and all(w.end-w.start <= 55 for w in windows)
    assert segment == before and ''.join(w.text for w in windows) == text
    assert windows[0].words[-1] == segment.words[80]
    assert windows[0].start == 0 and windows[-1].end == 154
    assert all(a.end==b.start for a,b in zip(windows,windows[1:]))
    assert [word for w in windows for word in w.words] == segment.words
    assert all(w.segment_id == 14 for w in windows)


def test_dense_text_without_measured_words_preserves_characters_and_estimated_status():
    row = SpeechSegment(19,12.,42.,'这是一条连续的长字幕 ' * 75,.9,[],speaker='主播')
    parts = request_windows(row)
    assert len(parts) >= 3 and all(len(p.text) <= 240 for p in parts)
    assert ''.join(p.text for p in parts) == row.text
    assert all(p.speaker == '主播' and p.caption_arbitration['polish_request_clock']=='request_only_estimate'
               and not p.words for p in parts)
    short = SpeechSegment(19,12.,42.,'短句',.9,[])
    assert request_windows(short)[0] is short


@pytest.mark.parametrize('base,relay', [
    ('https://api.deepseek.com/v1',False), ('https://api.openai.com/v1',False),
    ('https://ai-api.minekuai.cn/v1',True), ('https://api.deepseek.com.example.org/v1',True),
])
def test_relay_capabilities_depend_on_host(base, relay):
    from twobyteasr.providers.llm_config import is_relay_endpoint
    assert is_relay_endpoint(base) is relay


def test_reasoning_advice_requires_observed_tokens():
    from twobyteasr.providers.reasoning_adapter import disable_guidance
    for token_count in (0, None):
        assert not disable_guidance('disable_not_configured', token_count)
    advice = disable_guidance('disable_not_configured', 24)
    assert all(s in advice for s in ('stream','非思考模型','自定义思考 JSON'))


def test_saved_override_survives_profile_and_task_snapshot(monkeypatch):
    from twobyteasr.providers.llm_config import update_active_profile, active_service_values
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
    from twobyteasr.storage.settings import _merge_known_settings, DEFAULT_SETTINGS
    settings = {'models': {'ai_service':'custom'}, 'switches': {}}
    url = 'https://ai-api.minekuai.cn/v1'
    update_active_profile(settings, base_url=url, model='deepseek-v4.1-flash-1017', structured_output=True)
    snapshot = resolve_provider_snapshot(settings, stage='polish')
    assert not snapshot.structured_output and snapshot.endpoint()['relay_stream'] == 'on'
    update_active_profile(settings, stream=False)
    saved, _ = _merge_known_settings(DEFAULT_SETTINGS, settings)
    assert active_service_values(saved)['stream'] is False
    after = resolve_provider_snapshot(saved, stage='polish')
    assert after.endpoint()['relay_stream'] == 'off' and after.fingerprint != snapshot.fingerprint


def test_full_request_path_and_retry_cache_preserve_parent_identity(context,monkeypatch):
    from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
    from twobyteasr.subtitle_rules.polishing import call_correction_api
    words = [WordUnit(i, i+.8, '甲乙丙丁'[i%4], .91) for i in range(154)]
    original = ''.join(w.text for w in words)
    segment = SpeechSegment(37,0,154,original,.92,words,speaker='S01',firered_text=original)
    seen = []
    def complete(messages, **options):
        cues = json.loads(messages[1]['content'])['cues']
        assert len(cues) == 1 and cues[0]['id'] == 37
        seen.append(cues[0]['primary_text'])
        return json.dumps({'checked_ids':[37], 'cues':[]})
    monkeypatch.setattr('twobyteasr.providers.ai_providers.provider_for_stage',
                        lambda *_args, **_kw:SimpleNamespace(complete=complete))
    _, _, cache = context
    for attempt in range(2):
        value = call_correction_api([segment], [], '', '', '本地回放', '', [], [], [], _cache_context=cache)
        assert value == {37:original} and value.succeeded == {37}
        assert segment.text == original and segment.words == words
        assert len(seen) >= 3 and ''.join(seen) == original
        assert value.details[37]['windows'][-1]['span'][1] == len(original)


def test_corrected_and_failed_windows_keep_offsets_and_unmodified_text():
    from twobyteasr.recognition.transcript_data import SpeechSegment
    from twobyteasr.recognition.polish_input_windows import request_windows, merge_window_answers
    from twobyteasr.subtitle_rules.polishing import PolishBatchResult, filter_untrusted_polished_text
    original = '这一条是专五 ' * 70
    parent = SpeechSegment(8,0,154,original,.91,[])
    windows = request_windows(parent)
    answers = []
    for i, w in enumerate(windows):
        start = w.text.index('专五')
        out = w.text[:start]+'专武'+w.text[start+2:]
        ok = i != 1
        answer = PolishBatchResult({8:out}, succeeded={8} if ok else set(),
            failures={} if ok else {8:'total_timeout'}, details={8:dict(accepted_edits=[
                {'from':'专五','to':'专武','start':start,'end':start+2}] if ok else [])})
        answers.append((w,answer))
    detail, failures, _, _ = merge_window_answers(parent, answers)
    assert failures == {8:'total_timeout'} and len(detail['accepted_edits']) == len(windows)-1
    for edit in detail['accepted_edits']:
        assert original[edit['start']:edit['end']] == '专五'
    assert filter_untrusted_polished_text(original,detail['validated_text'],[],[],
        detail['accepted_edits']).count('专武') == len(windows)-1
