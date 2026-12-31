"""Strict tool schema for chat completions, with per-model JSON mode fallback."""
from __future__ import annotations

import copy
import json
import threading
from urllib.parse import urlsplit, urlunsplit

STRICT_TOOL_NAME = "submit_answer"
OFFICIAL_DEEPSEEK_HOST = "api.deepseek.com"
_UNSUPPORTED_KEYWORDS = ("minLength", "maxLength", "minItems", "maxItems")
# An explicit request rejection is different from an answer with a bad
# shape. The latter, a partial reply and an uncertain delivery may already
# have consumed the request. Retain the diagnostic for the caller instead.
FALLBACK_CATEGORIES = frozenset({"request_rejected", "unsupported_parameters"})
_REJECTED: set[tuple[str, str, str]] = set()
_LOCK = threading.Lock()


def may_fallback(error):
    """Only a rejected capability, never an accepted or possibly billed operation."""
    category = getattr(error, 'category', '')
    if category not in FALLBACK_CATEGORIES:
        return False
    report = getattr(error, 'report', None)
    report = report if isinstance(report, dict) else {}
    if any(report.get(k) for k in ('usage', 'reported_usage', 'total_tokens', 'completion_tokens',
                                    'partial', 'response_started', 'received_content')):
        return False
    code = getattr(error, 'status_code', None) or report.get('http_status')
    if code is None:
        return category == 'unsupported_parameters' or str(error).startswith(('HTTP 400', 'HTTP 422'))
    return str(code) in ('400', '422')


def strict_schema(schema):
    """The same contract in the strict subset: all keys required, optional ones nullable.

    A property with no schema (``{}``, free-form metadata) cannot be expressed and is left
    out, so a strict answer simply never carries it.
    """
    def convert(node, optional=False):
        if not isinstance(node, dict) or not node:
            return None
        node = {key: copy.deepcopy(value) for key, value in node.items() if key not in _UNSUPPORTED_KEYWORDS}
        kind = node.get('type')
        if kind == 'object':
            required = set(node.get('required') or ())
            properties = {}
            for key, value in (node.get('properties') or {}).items():
                converted = convert(value, optional=key not in required)
                if converted is not None:
                    properties[key] = converted
            node.update(properties=properties, required=list(properties), additionalProperties=False)
        elif kind == 'array' and isinstance(node.get('items'), dict):
            node['items'] = convert(node['items']) or {'type': 'string'}
        if optional:
            return {'anyOf': [node, {'type': 'null'}]}
        return node
    return convert(schema)


def drop_strict_nulls(value, schema):
    """Remove the nulls strict mode uses for keys the original contract leaves optional.

    Local validation keeps rejecting a null position or edit type in JSON mode; only the
    keys ``strict_schema`` itself made nullable are read as absent.
    """
    if not isinstance(schema, dict):
        return value
    if isinstance(value, dict) and schema.get('type') == 'object':
        required = set(schema.get('required') or ())
        properties = schema.get('properties') or {}
        return {key: drop_strict_nulls(item, properties.get(key)) for key, item in value.items()
                if not (item is None and key not in required)}
    if isinstance(value, list) and schema.get('type') == 'array':
        return [drop_strict_nulls(item, schema.get('items')) for item in value]
    return value


def beta_url(url):
    """The official endpoint's beta chat URL, or '' for any other host."""
    parts = urlsplit(str(url or ''))
    if parts.scheme != 'https' or (parts.hostname or '').lower() != OFFICIAL_DEEPSEEK_HOST:
        return ''
    return urlunsplit(parts._replace(path='/beta/chat/completions', query='', fragment=''))


def enabled_for_task(stage='polish', default=True):
    from ..recognition.run_context import get_runtime_context
    settings = getattr(get_runtime_context(), 'asr_settings_snapshot', None)
    if not settings:
        import subtitle_core as core
        settings = getattr(core, 'RUNTIME_SETTINGS', None) or {}
    models = (settings or {}).get('models', {}) or {}
    prefix = 'group' if stage != 'polish' or (settings or {}).get('switches', {}).get('unified_glm_processing') else 'polish'
    return bool(models.get(f'{prefix}_strict_output', default))


def _key(endpoint):
    return (str(endpoint.get('provider') or ''), str(endpoint.get('model') or ''), str(endpoint.get('url') or endpoint.get('base_url') or ''))


def request_for(endpoint, schema, *, streamed, stage='polish'):
    """The strict tool request to try first, or None to use JSON mode directly."""
    if not schema or endpoint.get('protocol') not in (None, '', 'openai_compatible_chat', 'chat'):
        return None
    address = endpoint.get('url') or endpoint.get('base_url')
    model = str(endpoint.get('model', '')).lower()
    url = beta_url(address)
    if url:
        modern = model.startswith(('deepseek-v4', 'deepseek-flash', 'deepseek-v3.2'))
        if not streamed and not modern:
            return None
    elif (urlsplit(address or '').hostname == 'api.openai.com' and model.startswith(('gpt-4o', 'gpt-4.1', 'gpt-5'))
          or endpoint.get('strict_tools') is True):
        modern = True
        url = address
    else:
        return None
    enabled = endpoint.get('strict_output')
    if enabled is None:
        enabled = enabled_for_task(stage, modern)
    elif not modern:
        return None
    if not url or not enabled:
        return None
    with _LOCK:
        if _key(endpoint) in _REJECTED:
            return None
    converted = strict_schema(schema)
    if converted is None:
        return None
    return {'name': STRICT_TOOL_NAME, 'schema': converted, 'url': url,
            'description': 'Return the complete answer object defined by the system prompt.'}


def remember_rejection(endpoint, error):
    """Keep this endpoint on JSON mode for the rest of the process; say why once."""
    with _LOCK:
        first = _key(endpoint) not in _REJECTED
        _REJECTED.add(_key(endpoint))
    if first:
        try:
            from ..recognition.cache import record_run_event
            record_run_event('strict_structured_output_fallback', provider=endpoint.get('provider'),
                             model=endpoint.get('model'), category=str(getattr(error, 'category', '') or ''),
                             error=str(error)[:300], action='json_mode_for_rest_of_process')
        except Exception:
            pass


def clear_rejections():
    with _LOCK:
        _REJECTED.clear()


def fields(tool):
    return dict(tools=[dict(type="function", function=dict(name=tool["name"], strict=True,
                description=tool.get("description", ""), parameters=tool["schema"]))],
                tool_choice=dict(type="function", function=dict(name=tool["name"])))


def arguments(message):
    from .llm_adapter import LLMRequestError
    calls = message.get("tool_calls") or []
    if len(calls) == 1 and isinstance(calls[0], dict):
        fn = calls[0].get("function") or {}
        if isinstance(fn, dict) and fn.get("name") == STRICT_TOOL_NAME and isinstance(fn.get("arguments"), str):
            return fn["arguments"]
    raise LLMRequestError("严格输出没有返回唯一的提交结果", category="format_mismatch")


def checked(text, schema):
    from jsonschema import Draft202012Validator
    from .ai_providers import AIProviderError, _extract_json_object
    answer = _extract_json_object(text)
    if not Draft202012Validator(strict_schema(schema)).is_valid(answer):
        raise AIProviderError("严格输出字段不完整", category="format_mismatch")
    cleaned = drop_strict_nulls(answer, schema)
    if not Draft202012Validator(schema).is_valid(cleaned):
        raise AIProviderError("严格输出字段无效", category="format_mismatch")
    return cleaned
