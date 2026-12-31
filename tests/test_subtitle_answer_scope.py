"""Subtitle requests can trust only one complete, correctly addressed answer."""
import json

import pytest
import subtitle_core

from twobyteasr.providers import response_json
from twobyteasr.providers.ai_providers import AIProvider, AIProviderError
from twobyteasr.subtitle_rules.grouping_quality_request import _parse_windows


BODY = {"id": 31, "source_text": "甲乙丙丁"}
FINAL = '{"checked_ids":[31],"cues":[{"id":31,"edits":[]}]}'
THOUGHT = '<think>{"checked_ids":[999],"cues":[]}</think>\n'
FENCE = chr(96) * 3


class OneReply(AIProvider):
    def __init__(self, value):
        self.value = value
        self.calls = 0

    def complete(self, *args, **kwargs):
        self.calls += 1
        return self.value


@pytest.mark.parametrize("reply", [THOUGHT + FINAL, THOUGHT + FENCE + "JSON\n" + FINAL + "\n" + FENCE])
def test_real_structured_dispatch_accepts_one_final_answer(reply):
    service = OneReply(reply)
    result = service.structured_complete([], {"type": "object"}, stage="polished")
    response_json.check_review_ids(result, [31])
    assert result == json.loads(FINAL) and service.calls == 1


@pytest.mark.parametrize("raw", [FENCE + "json\n" + FINAL, THOUGHT, THOUGHT + FINAL[:-1],
                                 "log " + FINAL, FINAL + FINAL, FINAL + "\n" + FENCE,
                                 '{"cues":[],"c\\u0075es":[]}', '{"id":NaN}', '<think>' + FINAL])
def test_no_repair_of_a_truncated_fence_or_reasoning_as_a_reply(raw):
    service = OneReply(raw)
    with pytest.raises(AIProviderError) as error:
        service.structured_complete([], {"type": "object"}, stage="polished")
    assert "999" not in str(getattr(error.value, "partial", ""))
    assert service.calls == 1


@pytest.mark.parametrize("envelope", [
    {"id": 40}, {"id": True}, {"id": "31"}, {"windows": None},
    {"id": 31, "windows": None}, {"cue_id": 31}, {"answer": {"id": 31}},
])
def test_bare_retry_cannot_reassign_a_window(envelope):
    cuts, _ = _parse_windows(json.dumps(dict(envelope, boundaries=[2, 4])), [BODY])
    assert not cuts


@pytest.mark.parametrize("good", [{"boundaries": [2, 4]}, {"id": 31, "boundaries": [2, 4]},
                                   {"windows": [{"id": 31, "boundaries": [2, 4]}]}])
def test_bare_or_addressed_compatible_answer(good):
    assert _parse_windows(THOUGHT + json.dumps(good), [BODY]) == ({31: [2, 4]}, {})


def test_other_stages_never_take_a_log_or_reasoning_block():
    with pytest.raises(AIProviderError):
        OneReply(THOUGHT + FINAL).structured_complete([], {}, stage="unrelated")
