"""Synthetic transport only. Unknown model aliases do not inherit service-specific controls."""
import pytest
from twobyteasr.providers.ai_providers import OpenAICompatibleProvider


@pytest.mark.parametrize("model", ["deepseek-v4-flash", "fixture"])
@pytest.mark.parametrize("op,scope,plan", [
    ("generate", "three_new_candidates", True), ("generate", "one_full_creative_redo", True),
    ("generate", "design_directions", True), ("generate", "one_candidate", False),
    ("generate", "render_repair", False), ("local_patch", "single_candidate", False),
    ("polish", "transcript", False)])
def test_planning_at_the_model_boundary(monkeypatch, op, scope, plan, model):
    service = OpenAICompatibleProvider(endpoint=dict(provider="deepseek", model=model, api_key="fixture", strict_output=False,
        url="https://api.deepseek.com/chat/completions", base_url="https://api.deepseek.com"))
    monkeypatch.setattr("twobyteasr.providers.provider_input_budget.prepare_input", lambda messages, **kw: (messages, {}))
    sent = []

    def capture(url, headers, body, *args, **kwargs):
        sent.append(body)
        return '{"ok":true}'

    monkeypatch.setattr("twobyteasr.providers.provider_stream.request_chat", capture)
    service.complete([{"role": "user", "content": "JSON"}], json_schema={"type":"object"},
                     on_stream_event=lambda *_:None, operation_kind=op, input_scope={"kind": scope})
    assert len(sent) == 1 and sent[0]["model"] == model
    assert sent[0]["response_format"] == {"type": "json_object"}
    if model == "fixture":
        assert "thinking" not in sent[0] and "enable_thinking" not in sent[0]
    else:
        assert sent[0]["thinking"] == {"type": "enabled" if plan else "disabled"}


def test_strict_request_with_its_own_answer_contract(monkeypatch):
    from twobyteasr.providers import strict_tool_output as strict
    endpoint = dict(provider="deepseek", model="deepseek-v4-flash", api_key="fixture", strict_output=True,
                    url="https://api.deepseek.com/chat/completions", base_url="https://api.deepseek.com")
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
    received = []

    def capture(url, headers, body, *args, **kwargs):
        received.append(body)
        return '{"ok":true}'

    monkeypatch.setattr(strict, "_REJECTED", set())
    monkeypatch.setattr("twobyteasr.providers.provider_stream.request_chat", capture)
    monkeypatch.setattr("twobyteasr.providers.provider_input_budget.prepare_input", lambda messages, **kw: (messages, {}))
    result = OpenAICompatibleProvider(endpoint=endpoint).complete(
        [{"role": "user", "content": "JSON"}], json_schema=schema, on_stream_event=lambda *_:None,
        operation_kind="generate", input_scope={"kind": "three_new_candidates"})
    assert strict.checked(result, schema) == {"ok": True}
    assert len(received) == 1 and received[0]["tools"][0]["function"]["strict"]
    assert received[0]["thinking"] == {"type": "enabled"}
    assert received[0]["model"] == endpoint["model"]
