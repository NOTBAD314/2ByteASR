"""What a self-hosted OpenAI-compatible server says when a request does not fit.

2026-12-20 (user report, Hy-MT3 on a local server): 「重新测试」 sends one short
line and passes, a translation batch is about 5000 characters and is refused
with HTTP 400 because it does not fit the loaded context. That refusal is about
the size of one request: the caller can send less, and the service is not down.

Every server words it differently, so the wording is matched here, once.
"""
from __future__ import annotations

import re

CONTEXT_CODES = frozenset({'exceed_context_size_error', 'context_length_exceeded'})
_CONTEXT_TEXT = re.compile(
    r'exceeds? the available context size'              # llama.cpp server
    r'|maximum context length'                          # vLLM, OpenAI and most relays
    r'|context length of only \d+'                      # LM Studio
    r'|initial prompt is greater than the context'      # LM Studio
    r'|tokens to keep from the initial prompt'          # LM Studio
    r'|requested tokens \(\d+\) exceed context window'  # llama-cpp-python
    r'|prompt is too long',
    re.IGNORECASE)
_FORMAT_TEXT = re.compile(r'response_format|json_object|structured output', re.IGNORECASE)

CONTEXT_HINT = '这一批内容超过了模型加载的上下文长度'


def error_fields(error) -> tuple[str, str]:
    """(code, message) of a provider error body; LM Studio sends a bare string instead of an object."""
    if isinstance(error, dict):
        return (' '.join(str(error.get(key) or '') for key in ('code', 'type')).casefold(),
                str(error.get('message') or ''))
    return '', str(error or '') if isinstance(error, str) else ''


def context_overflow(status, error) -> bool:
    """Was this request refused because it is larger than the model's context?"""
    if status not in (400, 413, 422, 500):
        return False
    code, message = error_fields(error)
    return any(name in code.split() for name in CONTEXT_CODES) or bool(_CONTEXT_TEXT.search(message))


def response_format_rejected(status, message) -> bool:
    """LM Studio accepts 'json_schema' and 'text' only and answers 400 to JSON mode."""
    return status in (400, 422) and bool(_FORMAT_TEXT.search(str(message or '')))
