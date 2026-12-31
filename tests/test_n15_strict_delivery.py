"""No network. Distinguish a rejected wire option from an answer that may already cost the user."""
import json

import pytest

from twobyteasr.providers import provider_stream, strict_tool_output as strict
from twobyteasr.providers.ai_providers import AIProviderError, OpenAICompatibleProvider
from twobyteasr.providers.llm_adapter import LLMRequestError


SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
MODES = [("generate", "three_new_candidates", True), ("generate", "one_full_creative_redo", True),
         ("generate", "design_directions", True), ("generate", "one_candidate", False),
         ("generate", "render_repair", False), ("local_patch", "single_candidate", False),
         ("polish", "transcript", False)]


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.setattr(strict, "_REJECTED", set())
    sent = []

    def send(model, answer, mode, structured):
        def capture(url, headers, body, *args, **kwargs):
            sent.append(body)
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(provider_stream, "request_chat", capture)
        api = OpenAICompatibleProvider(endpoint=dict(
            provider="deepseek", model=model, api_key="fixture",
            base_url="https://api.deepseek.com", url="https://api.deepseek.com/chat/completions"))
        op, scope, _ = mode
        opts = dict(on_stream_event=lambda *_: None, operation_kind=op, input_scope={"kind": scope, **({"allowed_paths": ["style.color"]} if op == "local_patch" else {})})
        messages = [{"role": "user", "content": "JSON"}]
        if structured:
            return api.structured_complete(messages, SCHEMA, **opts)
        return json.loads(api.complete(messages, json_schema=SCHEMA, **opts))

    return send, sent


@pytest.mark.parametrize("model", ["deepseek-v4-flash", "fixture"])
@pytest.mark.parametrize("mode", MODES)
def test_implicit_policy_complete_schema(transport, model, mode):
    send, sent = transport
    assert send(model, '{"ok":true}', mode, False) == {"ok": True}
    assert len(sent) == 1 and sent[0]["model"] == model
    if "tools" in sent[0]:
        assert sent[0]["tools"][0]["function"]["strict"]
    else:
        assert sent[0]["response_format"] == {"type": "json_object"}
    if model == "fixture":
        assert "thinking" not in sent[0] and "enable_thinking" not in sent[0]
    else:
        assert sent[0]["thinking"] == {"type": "enabled" if mode[2] else "disabled"}


@pytest.mark.parametrize("structured", [True, False])
@pytest.mark.parametrize("kind", ["bad_shape", "garbled", "no_body", "reasoning", "unknown"])
def test_an_answer_or_uncertain_delivery_cannot_be_replayed(transport, kind, structured):
    send, sent = transport
    answer = {"bad_shape": '{"wrong":true}', "garbled": "{incomplete",
              "no_body": LLMRequestError("empty", category="provider_no_body"),
              "reasoning": LLMRequestError("thinking only", category="reasoning_only"),
              "unknown": LLMRequestError("waiting", category="timeout")}[kind]
    with pytest.raises((AIProviderError, ValueError, LLMRequestError)):
        send("deepseek-v4-flash", answer, MODES[0], structured)
    assert len(sent) == 1 and sent[0]["tools"][0]["function"]["strict"]


@pytest.mark.parametrize("model", ["deepseek-v4-flash", "fixture"])
def test_original_open_schema_with_a_completed_but_invalid_answer(transport, model):
    send, sent = transport
    with pytest.raises(AIProviderError, match="严格输出"):
        send(model, '{"wrong":true}', MODES[0], False)
    assert len(sent) == 1 and sent[0]["model"] == model


@pytest.mark.parametrize("structured", [True, False])
def test_explicit_parameter_rejection_can_fall_back(monkeypatch, transport, structured):
    _, sent = transport

    def reply(url, headers, body, *args, **kwargs):
        sent.append(body)
        if "tools" in body:
            exc = LLMRequestError("HTTP 400", category="request_rejected")
            exc.status_code = 400
            raise exc
        return '{"ok":true}'

    monkeypatch.setattr(provider_stream, "request_chat", reply)
    api = OpenAICompatibleProvider(endpoint=dict(provider="deepseek", model="deepseek-v4-flash", api_key="fixture",
        base_url="https://api.deepseek.com", url="https://api.deepseek.com/chat/completions"))
    opts = dict(on_stream_event=lambda *_:None, operation_kind="generate", input_scope={"kind":"three_new_candidates"})
    messages = [{"role": "user", "content": "JSON"}]
    if structured:
        assert api.structured_complete(messages, SCHEMA, **opts) == {"ok":True}
    else:
        assert json.loads(api.complete(messages, json_schema=SCHEMA, **opts)) == {"ok": True}
    assert len(sent) == 2 and "tools" in sent[0] and "tools" not in sent[1]
    assert sent[1]["response_format"] == {"type": "json_object"}
