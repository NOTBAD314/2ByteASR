"""OpenRouter relay (custom OpenAI-compatible service), user report 2026-12-10.

1. The connection test failed with conflicting_final although the request
   succeeded: OpenRouter ends a stream with two ``finish_reason: "stop"``
   chunks; the second one only adds ``usage``.
2. Unticking "stream" passed the connection test, but recognition tasks still
   streamed: the save path kept ``polish_stream`` / ``group_stream`` at True.
"""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from twobyteasr.providers.provider_stream import StreamProtocolError, chat_body

OPENROUTER = "https://openrouter.ai/api/v1"
MODEL = "x-ai/grok-4.3"


def sse(packet):
    return ("data: " + json.dumps(packet, ensure_ascii=False) + "\n\n").encode("utf8")


def chunk(delta, finish=None, **extra):
    choice = dict(index=0, delta=delta, finish_reason=finish, native_finish_reason=finish, logprobs=None)
    return sse(dict(id="gen-1765", provider="xAI", model=MODEL, object="chat.completion.chunk",
                    created=1765353600, choices=[choice], **extra))


USAGE = {"prompt_tokens": 120, "completion_tokens": 9, "total_tokens": 129,
         "completion_tokens_details": {"reasoning_tokens": 0}}


def openrouter_stream(body, *, tail=None):
    """What OpenRouter sends with ``stream_options.include_usage``."""
    parts = [b": OPENROUTER PROCESSING\n\n"]
    parts += [chunk({"role": "assistant", "content": c}) for c in body]
    parts.append(chunk({"role": "assistant", "content": ""}, "stop"))
    parts.append(tail if tail is not None else chunk({"role": "assistant", "content": ""}, "stop", usage=USAGE))
    parts.append(b"data: [DONE]\n\n")
    return b"".join(parts)


def test_openrouter_repeated_stop_with_usage_is_one_final_body():
    diagnostics, events = {}, []
    body = chat_body([openrouter_stream('{"ok":true}')], diagnostics, lambda *a: events.append(a))
    assert body == '{"ok":true}'
    assert diagnostics["completed"] and diagnostics["finish_reason"] == "stop"
    assert diagnostics["prompt_tokens"] == 120 and diagnostics["total_tokens"] == 129
    assert sum(kind == "final" for kind, _ in events) == 1


def test_repeated_stop_without_usage_is_also_harmless():
    tail = chunk({"content": ""}, "stop")
    assert chat_body([openrouter_stream("好", tail=tail)], {}) == "好"


@pytest.mark.parametrize("tail", [
    chunk({"content": "多出来的正文"}, "stop", usage=USAGE),   # text after the final
    chunk({"content": ""}, "length", usage=USAGE),             # a different final
    chunk({"reasoning": "迟到的思考"}, "stop"),                 # reasoning after the final
    chunk({"content": "多出来的正文"}),                          # text without a finish
])
def test_real_conflicts_after_the_final_still_fail(tail):
    with pytest.raises(StreamProtocolError) as exc:
        chat_body([openrouter_stream('{"ok":true}', tail=tail)], {})
    assert exc.value.category == "conflicting_final"


def test_strict_tool_stream_tolerates_a_repeated_tool_calls_final():
    call = lambda args: {"tool_calls": [{"index": 0, "function": {"name": "answer", "arguments": args}}]}
    raw = b"".join([chunk(call('{"ok":')), chunk(call("true}")), chunk({}, "tool_calls"),
                    chunk({}, "tool_calls", usage=USAGE), b"data: [DONE]\n\n"])
    assert chat_body([raw], {}, tool_name="answer") == '{"ok":true}'


# --- the stream switch must reach the task, not only the connection test ---

@pytest.fixture()
def isolated_save(tmp_path, monkeypatch):
    import twobyteasr.storage.settings as settings_module
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(settings_module, "stable_settings_root", lambda: tmp_path)
    for module in ("twobyteasr.app.ui", "twobyteasr.providers.endpoint_editor_ui"):
        monkeypatch.setattr(f"{module}.resolve_api_key", lambda stage: ("", "未配置"))
        monkeypatch.setattr(f"{module}.read_api_key", lambda _provider, _base_url="": ("", "未配置"))
    monkeypatch.setattr("twobyteasr.app.ui.save_api_key_for", lambda *a: None)
    monkeypatch.setattr("twobyteasr.app.ui.delete_api_key_for", lambda *a: None)
    import subtitle_core as legacy
    original = json.loads(json.dumps(legacy.RUNTIME_SETTINGS, ensure_ascii=False))
    yield legacy
    legacy.RUNTIME_SETTINGS = original


def editor_values(stream):
    return {"service": "custom", "transport": "openai_compatible", "provider": "custom",
            "model": MODEL, "base_url": OPENROUTER, "protocol": "auto", "key": "",
            "key_state": "unchanged", "json_mode": True, "structured_output": False, "stream": stream}


def persist(legacy, stream, *, unified):
    from twobyteasr.app.ui import persist_ai_configuration
    persist_ai_configuration(legacy, editor_values(stream), editor_values(stream), unified=unified,
                             share_key=True, require_ready=False, use_ai_grouping=True, enable_ai_polish=True)


@pytest.mark.parametrize("unified", [True, False])
def test_unticked_stream_reaches_saved_settings_and_task_snapshots(isolated_save, unified):
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
    from twobyteasr.providers.llm_config import endpoint_from_settings
    from twobyteasr.storage.settings import load_runtime_settings
    legacy = isolated_save
    persist(legacy, False, unified=unified)
    reloaded, _path, _warnings = load_runtime_settings()
    for settings in (legacy.RUNTIME_SETTINGS, reloaded):
        models = settings["models"]
        assert models["provider_profiles"]["custom"]["stream"] is False
        assert models["polish_stream"] is False and models["group_stream"] is False
        for stage in ("polish", "group"):
            assert resolve_provider_snapshot(settings, stage=stage).endpoint()["relay_stream"] == "off"
            assert endpoint_from_settings(settings, stage)["relay_stream"] == "off"
    # Ticking it again turns streaming back on everywhere.
    persist(legacy, True, unified=unified)
    reloaded, _path, _warnings = load_runtime_settings()
    assert reloaded["models"]["polish_stream"] is True and reloaded["models"]["group_stream"] is True
    for stage in ("polish", "group"):
        assert resolve_provider_snapshot(reloaded, stage=stage).endpoint()["relay_stream"] == "on"
