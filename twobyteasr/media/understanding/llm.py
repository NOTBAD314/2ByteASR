"""Asking a model, with the bill agreed first.

Requests are planned completely before the first one is sent. ``ask`` compares the most the plan can use with a
``Permit`` and refuses to start when it is larger; there is no default permit and nothing here creates one. While
it runs, what the service reports counts instead of the estimate, and a request that could go over the permit is
not sent. A reply is stored by the hash of its request, so repeating an analysis asks nothing again.

``FixedReplies`` answers from a file and never touches the network. It is what the tests, the demo and the
strategy comparison use. ``Model`` wraps a provider of this application (``providers.ai_providers``) that the
caller has configured and passes in. ``Rehearsal`` answers nothing and writes down what would be asked.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re

from .contract import key_of

# A rough count for planning: about one token per Chinese character and four Latin letters per token.
REPLY_TOKENS = 1_500            # what a reply usually takes
REPLY_LIMIT = 4_000             # what a service may write before it is cut off; sent with every request
# Trying these again would fail the same way, so the rest of the plan stays unsent.
HOPELESS = frozenset({'cancelled', 'request_limit', 'quota_exhausted', 'auth_error', 'auth_config', 'authentication_required', 'permission_denied',
                      'upgrade_required', 'not_installed', 'configuration_error', 'model_not_supported', 'unknown_model', 'model_unavailable', 'unavailable',
                      'reasoning_parameter_incompatible'})


AT_THE_LIMIT = '到了同意的上限'


class NotPermitted(PermissionError):
    """The plan was not agreed to, or is larger than what was agreed."""


class NoReply(RuntimeError):
    """The model gave no usable answer to one request."""

    def __init__(self, message, category=''):
        super().__init__(message)
        self.category = category


@dataclass(frozen=True)
class Permit:
    """A person's agreement to spend. ``granted_by`` is recorded in the result's warnings."""
    granted_by: str
    max_requests: int
    max_tokens: int


@dataclass(frozen=True)
class Request:
    stage: str
    system: str
    user: str
    schema: dict = field(hash=False)
    first: int = 0                  # captions before the first one shown; its lines are numbered from first + 1

    @property
    def key(self) -> str:
        return self._key(self.user)

    @property
    def place_key(self) -> str:
        """The same captions further up or down the video: deleting a line early on must not pay for the rest again."""
        return self._key(_NUMBERED.sub(lambda match: f'{int(match[1]) - self.first}|', self.user)) if self.first else self.key

    def _key(self, user):
        return key_of(self.stage, self.system, user, json.dumps(self.schema, sort_keys=True, ensure_ascii=False), size=12)

    @property
    def tokens(self) -> int:
        """Estimated input tokens."""
        text = ''.join(message['content'] for message in self.messages())
        wide = sum(1 for char in text if ord(char) > 0x2e7f)
        return wide + (len(text) - wide) // 4 + 1

    def most(self, reply_limit: int = REPLY_LIMIT) -> int:
        """Tokens this request cannot be expected to exceed: services count Chinese differently."""
        return self.tokens * 3 // 2 + reply_limit

    def messages(self) -> list[dict]:
        # Many services only promise some JSON object: the shape has to be in the words they read.
        shape = json.dumps(self.schema, ensure_ascii=False, separators=(',', ':'))
        return [{'role': 'system', 'content': f'{self.system}\n只输出一个 JSON 对象，结构符合这个 JSON Schema：{shape}'},
                {'role': 'user', 'content': self.user}]


@dataclass
class Bill:
    """What a strategy asked for: planned before, counted after."""
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    from_cache: int = 0
    failed: int = 0
    unsent: int = 0                 # planned, but the reading had stopped by then
    stopped: str = ''               # why, in words for people
    unanswered: list[str] = field(default_factory=list)         # stages of the requests that failed or were not sent
    in_a_row: int = 0               # failures since the last usable reply
    largest: int = 0                # tokens of the request that took the most

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class FixedReplies:
    """Replies written beforehand, by request key. A request without one fails like a model that is down."""
    free = True

    def __init__(self, source):
        self.name = 'fixed'
        if not isinstance(source, dict):
            source = json.loads(Path(source).read_text(encoding='utf-8'))['replies']
        self.replies = source

    def answer(self, request: Request) -> dict:
        try:
            return self.replies[request.key]
        except KeyError:
            raise NoReply('没有这个请求的固定回应') from None


class Rehearsal:
    """Sends nothing. ``asked`` is what a run under this name would have to send, given what is stored already."""
    free = True

    def __init__(self, name: str):
        self.name, self.asked = name, []

    def answer(self, request: Request) -> dict:
        self.asked.append(request)
        raise NoReply('只是预演，没有发送')


class Model:
    """A configured provider of this application. Costs money, so ``ask`` wants a permit.

    ``sent``: the list ``usage_ledger.watched`` fills with every request that really left, so that requests the
    provider repeats by itself and the tokens the service reports are what counts. Without it ``ask`` estimates.
    """
    free = False

    def __init__(self, provider, name: str, *, timeout=90, cancel_check=None, reply_limit=REPLY_LIMIT, sent=None, on_request=None):
        self.provider, self.name, self.timeout, self.cancel_check = provider, name, timeout, cancel_check
        self.reply_limit, self.sent, self.on_request = reply_limit, sent, on_request
        self.used = None                    # (requests, input tokens, output tokens) of the last answer, as reported

    def answer(self, request: Request) -> dict:
        self.used = 0, 0, 0
        if self.cancel_check is not None and self.cancel_check():
            raise NoReply('已停止', 'cancelled')
        if self.on_request is not None:
            self.on_request(request)
        before = len(self.sent or ())
        try:
            # No thinking where it can be switched off: it is paid for and leaves less room for the answer.
            # The operation kind keeps the provider from asking twice or testing the connection with a paid request.
            return self.provider.structured_complete(
                request.messages(), request.schema, timeout=self.timeout, cancel_check=self.cancel_check, max_tokens=self.reply_limit,
                temperature=0.2, stage='studio_content_reading', operation_kind='polish', enable_thinking=False, reasoning_user_override=True)
        except RuntimeError as exc:         # AIProviderError is one; its message is already written for people
            raise NoReply(str(exc), str(getattr(exc, 'category', ''))) from exc
        finally:
            self.used = _reported((self.sent or [])[before:])


def _reported(rows):
    """What the usage ledger knows of these requests; tokens are None when the service did not say."""
    usage = [row['usage'] for row in rows if row.get('usage')]
    if not rows:
        return None
    return (len(rows), *((sum(row.get(name) or 0 for row in usage) if usage else None) for name in ('input_tokens', 'output_tokens')))


_NUMBERED = re.compile(r'^(\d+)\|', re.M)


def _moved(reply, by: int):
    """A reply with every caption number in it changed by ``by``."""
    def number(value):
        text = str(value)
        return str(int(text) + by) if text.isascii() and text.isdigit() else value
    if not by:
        return reply
    if isinstance(reply, list):
        return [_moved(row, by) for row in reply]
    if isinstance(reply, dict):
        return {name: number(value) if name in ('start', 'cue') else [number(row) for row in value] if name in ('evidence', 'cues') and isinstance(value, list)
                else _moved(value, by) for name, value in reply.items()}
    return reply


def ask(requests, model, cache, *, permit: Permit | None = None, bill: Bill | None = None, reserve: int = 0) -> list[dict | None]:
    """One reply per request, None for one that failed. The whole plan is checked before anything is sent.

    ``reserve``: input tokens of one more request that depends on these replies. It has to fit as well, so a
    budget never pays for the first half of a job that cannot be finished.

    A paid reading ends early when the service says something that will not change, when two requests in a row
    fail, or when the next request could go over the permit. What was answered by then is stored and counts.
    """
    bill = bill if bill is not None else Bill()
    stored = [_moved(cache.get('reply', key_of(model.name, request.place_key, size=12)), request.first) for request in requests]
    open_requests = [request for request, reply in zip(requests, stored) if reply is None]
    limit = getattr(model, 'reply_limit', REPLY_LIMIT)
    count, tokens = most_of(open_requests, reserve, limit)
    if open_requests and not model.free and not bill.stopped:
        if permit is None:
            raise NotPermitted(f'需要先同意：{count} 次模型请求，最多 {tokens} tokens。没有发送任何请求')
        if bill.requests + count > permit.max_requests or bill.tokens + tokens > permit.max_tokens:
            raise NotPermitted(f'计划需要 {count} 次请求、最多 {tokens} tokens，超过同意的上限（'
                               f'{permit.max_requests} 次、{permit.max_tokens} tokens）。没有发送任何请求')
    replies = []
    for request, reply in zip(requests, stored):
        if reply is not None:
            bill.from_cache += 1
        else:
            if not model.free and not bill.stopped and (
                    bill.requests >= permit.max_requests or bill.tokens + max(request.most(limit), bill.largest) > permit.max_tokens):
                bill.stopped = AT_THE_LIMIT
            if bill.stopped:
                bill.unsent += 1
            else:
                reply = _asked(request, model, cache, bill)
            if reply is None:
                bill.unanswered.append(request.stage)
        replies.append(reply)
    return replies


def most_of(requests, reserve: int = 0, limit: int = REPLY_LIMIT) -> tuple[int, int]:
    """(requests, tokens) sending these can take at most, with the follow-up ``reserve`` is for."""
    if not requests:
        return 0, 0
    follow = reserve * 3 // 2 + limit if reserve else 0
    return len(requests) + bool(reserve), sum(request.most(limit) for request in requests) + follow


def _asked(request, model, cache, bill):
    """The reply to one request that is sent now, or None. ``bill`` learns what it took."""
    reply, took = None, [1, request.tokens, 0]
    try:
        reply = model.answer(request)
        if not isinstance(reply, dict) or not set(reply) & set(request.schema['properties']):
            reply = None
            raise NoReply('模型的回应不是要求的 JSON 对象')
    except NoReply as exc:
        bill.failed += 1
        bill.in_a_row += 1
        if not model.free and (exc.category in HOPELESS or bill.in_a_row > 1):
            bill.stopped = str(exc)
    else:
        bill.in_a_row = 0
        took[2] = len(json.dumps(reply, ensure_ascii=False))
        cache.put('reply', key_of(model.name, request.place_key, size=12), _moved(reply, -request.first))
        cache.save()                # paid for: kept even when the program ends before the reading does
    for at, value in enumerate(getattr(model, 'used', None) or ()):
        if value is not None:
            took[at] = value
    bill.largest = max(bill.largest, took[1] + took[2])
    bill.requests, bill.input_tokens, bill.output_tokens = bill.requests + took[0], bill.input_tokens + took[1], bill.output_tokens + took[2]
    return reply
