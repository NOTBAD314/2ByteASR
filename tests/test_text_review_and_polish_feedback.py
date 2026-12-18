"""Offline regressions for review-state and structured-polish feedback."""
import pytest
import subtitle_core  # noqa: F401 (initialize legacy facade)

from twobyteasr.recognition.model_execution import text_review_status
from twobyteasr.subtitle_rules.polishing import (
    _polish_fallback_message,
    _polish_format_retry_instruction,
)


@pytest.mark.parametrize("selected,skip,has_text,receipt,expected", [
    (False, "", False, {}, ("not_selected", "")),
    (True, "same_as_primary", False, {}, ("skipped", "same_as_primary")),
    (True, "same_execution_already_used_for_timeline", False, {},
     ("skipped", "same_execution_already_used_for_timeline")),
    (True, "", False, {"skipped": True, "failure_reason": "not_applicable"},
     ("skipped", "not_applicable")),
    (True, "", False, {"failed": True, "failure_reason": "empty_result"},
     ("empty", "empty_result")),
    (True, "", False, {"failed": True, "failure_reason": "environment_not_ready"},
     ("failed", "environment_not_ready")),
    (True, "", True, {"completed": True}, ("completed", "")),
])
def test_text_review_status(selected, skip, has_text, receipt, expected):
    assert text_review_status(
        selected=selected, skipped_reason=skip, has_text=has_text, receipt=receipt,
    ) == expected


@pytest.mark.parametrize("category,marker", [
    ("response_json_error", "整个 HTTP 响应"),
    ("response_schema_error", "所选接口协议"),
    ("conflicting_final", "流式终态"),
    ("structured_output_truncated", "被截断"),
    ("structured_empty_response", "空正文"),
    ("structured_json_parse_error", "不是单个合法的 JSON 对象"),
    ("structured_schema_error", "字段或字幕 ID"),
])
def test_polish_failure_tells_format_from_transport(category, marker):
    message = _polish_fallback_message(category, "raw response should not be included")
    assert marker in message
    assert "raw response should not be included" not in message


def test_polish_structured_error_retry_instructions_are_fixed_and_actionable():
    assert "不要数组外壳" in _polish_format_retry_instruction("structured_json_parse_error")
    assert "checked_ids" in _polish_format_retry_instruction("structured_schema_error")
    assert not _polish_format_retry_instruction("response_json_error")
    assert not _polish_format_retry_instruction("conflicting_final")
