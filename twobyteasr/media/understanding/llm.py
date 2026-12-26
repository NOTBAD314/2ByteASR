"""Asking a model, with the bill agreed first.

Requests are planned completely before the first one is sent. ``ask`` compares the plan with a ``Permit``
and refuses to start when it is larger; there is no default permit and nothing here creates one. A reply is
stored by the hash of its request, so repeating an analysis asks nothing again.

``FixedReplies`` answers from a file and never touches the network. It is what the tests, the demo and the
strategy comparison use. ``Model`` wraps a provider of this application (``providers.ai_providers``) that the
caller has configured and passes in.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re

from .contract import key_of

# A rough count for planning: about one token per Chinese character and four Latin letters per token.
REPLY_TOKENS = 1_500


class NotPermitted(PermissionError):
    """The plan was not agreed to, or is larger than what was agreed."""


class NoReply(RuntimeError):
    """The model gave no usable answer to one request."""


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
        text = self.system + self.user
        wide = sum(1 for char in text if ord(char) > 0x2e7f)
        return wide + (len(text) - wide) // 4 + 1

    def messages(self) -> list[dict]:
        return [{'role': 'system', 'content': self.system}, {'role': 'user', 'content': self.user}]


@dataclass
class Bill:
    """What a strategy asked for: planned before, counted after."""
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    from_cache: int = 0
    failed: int = 0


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


class Model:
    """A configured provider of this application. Costs money, so ``ask`` wants a permit."""
    free = False

    def __init__(self, provider, name: str, *, timeout=90, cancel_check=None):
        self.provider, self.name, self.timeout, self.cancel_check = provider, name, timeout, cancel_check

    def answer(self, request: Request) -> dict:
        try:
            return self.provider.structured_complete(request.messages(), request.schema, timeout=self.timeout, cancel_check=self.cancel_check)
        except RuntimeError as exc:         # AIProviderError is one; its message is already written for people
            raise NoReply(str(exc)) from exc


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
    """
    bill = bill if bill is not None else Bill()
    stored = [_moved(cache.get('reply', key_of(model.name, request.place_key, size=12)), request.first) for request in requests]
    open_requests = [request for request, reply in zip(requests, stored) if reply is None]
    tokens = sum(request.tokens + REPLY_TOKENS for request in open_requests)
    count = len(open_requests)
    if open_requests and reserve:
        tokens, count = tokens + reserve + REPLY_TOKENS, count + 1
    if open_requests and not model.free:
        if permit is None:
            raise NotPermitted(f'需要先同意：{count} 次模型请求，约 {tokens} tokens。没有发送任何请求')
        if bill.requests + count > permit.max_requests or bill.input_tokens + bill.output_tokens + tokens > permit.max_tokens:
            raise NotPermitted(f'计划需要 {count} 次请求、约 {tokens} tokens，超过同意的上限（'
                               f'{permit.max_requests} 次、{permit.max_tokens} tokens）。没有发送任何请求')
    replies = []
    for request, reply in zip(requests, stored):
        if reply is not None:
            bill.from_cache += 1
        else:
            bill.requests += 1
            bill.input_tokens += request.tokens
            try:
                reply = model.answer(request)
                if not isinstance(reply, dict):
                    raise NoReply('模型的回应不是 JSON 对象')
            except NoReply:
                bill.failed += 1
            else:
                bill.output_tokens += len(json.dumps(reply, ensure_ascii=False))
                cache.put('reply', key_of(model.name, request.place_key, size=12), _moved(reply, -request.first))
        replies.append(reply)
    return replies
